import asyncio
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import asyncpg
import httpx2
import jwt
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient
from moto import mock_aws
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.auth.dependencies import get_token_verifier
from app.auth.jwks import JWKSCache
from app.auth.tokens import CognitoTokenVerifier
from app.core.config import AuthMode, Environment, Settings, get_settings
from app.db.session import get_db_session
from app.main import create_app
from app.storage.audio import AudioStorage, build_s3_client, get_audio_storage

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

BACKEND_DIR = Path(__file__).resolve().parents[1]

# A separate database so tests never touch your local dev data.
TEST_DATABASE_URL = os.environ.get(
    "JOURNALY_TEST_DATABASE_URL",
    "postgresql+asyncpg://journaly:journaly@localhost:5432/journaly_test",
)


TEST_POOL_ID = "us-east-1_TestPool1"
TEST_CLIENT_ID = "test-app-client"
TEST_KID = "test-key-1"
TEST_BUCKET = "journaly-audio-test"
TEST_REGION = "us-east-1"


def make_settings(**overrides: Any) -> Settings:
    """Settings for tests: real Cognito mode, pointed at a made-up user pool."""
    fields: dict[str, Any] = {
        "environment": Environment.TEST,
        "database_url": TEST_DATABASE_URL,
        "auth_mode": AuthMode.COGNITO,
        "cognito_user_pool_id": TEST_POOL_ID,
        "cognito_app_client_id": TEST_CLIENT_ID,
        "audio_bucket": TEST_BUCKET,
        "aws_region": TEST_REGION,
    } | overrides
    return Settings(_env_file=None, **fields)


# ---------------------------------------------------------------- app fixtures (no DB)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    # Make the get_settings dependency return the test settings.
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------- database fixtures


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def with_database_name(database_url: str, name: str) -> str:
    """Same server and credentials, different database."""
    return make_url(database_url).set(database=name).render_as_string(hide_password=False)


async def reset_test_database(database_url: str) -> None:
    """Create the test database if needed, then wipe it to an empty schema."""
    url = make_url(database_url)
    # This DROPs everything in the database, so refuse anything not obviously a test DB.
    if not (url.database or "").endswith("_test"):
        raise RuntimeError(
            f"Refusing to reset database {url.database!r}: test database names must end in"
            " '_test'. Check JOURNALY_TEST_DATABASE_URL."
        )
    connect_args = {
        "user": url.username,
        "password": url.password,
        "host": url.host,
        "port": url.port,
    }
    try:
        admin = await asyncpg.connect(database="postgres", **connect_args)
    except OSError as exc:
        raise RuntimeError(
            f"Can't reach Postgres at {url.host}:{url.port}. Start it with `make up`."
        ) from exc
    try:
        exists = await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", url.database)
        if not exists:
            await admin.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await admin.close()

    conn = await asyncpg.connect(database=url.database, **connect_args)
    try:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_database() -> str:
    """Build the test schema by running the real Alembic migrations, once per test run.

    Using migrations (instead of Base.metadata.create_all) means every test run also proves
    the migrations work.
    """
    asyncio.run(reset_test_database(TEST_DATABASE_URL))
    command.upgrade(alembic_config(TEST_DATABASE_URL), "head")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
async def db_engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session whose changes are rolled back after each test, so tests stay independent.

    The outer transaction is never committed. "create_savepoint" means code under test can
    still call session.commit(): that only releases a SAVEPOINT inside the outer transaction.
    """
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


# ---------------------------------------------------------------- AWS fixtures


@pytest.fixture
def aws_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake AWS credentials for moto. If a mock were ever missed, boto3 would sign with these
    dummy keys (and fail) instead of finding your real ones and touching a real account."""
    for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", TEST_REGION)
    # Don't read ~/.aws/config or credentials files at all.
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)


@pytest.fixture
def audio_storage(settings: Settings, aws_credentials: None) -> Iterator[AudioStorage]:
    """AudioStorage backed by moto's in-memory S3, with the test bucket already created."""
    with mock_aws():
        client = build_s3_client(settings)
        client.create_bucket(Bucket=TEST_BUCKET)
        yield AudioStorage(client, TEST_BUCKET)


@pytest.fixture
def s3_client(audio_storage: AudioStorage, settings: Settings) -> "S3Client":
    """A raw boto3 client against the same moto S3, for tests to upload or inspect objects."""
    return build_s3_client(settings)


@pytest.fixture
def api_app(
    settings: Settings,
    db_session: AsyncSession,
    token_verifier: CognitoTokenVerifier,
    audio_storage: AudioStorage,
) -> FastAPI:
    """The app behind async_client. Take it to swap a dependency within one test."""
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db_session] = lambda: db_session
    # ASGITransport skips the lifespan, so provide what it would have built.
    app.dependency_overrides[get_token_verifier] = lambda: token_verifier
    app.dependency_overrides[get_audio_storage] = lambda: audio_storage
    return app


@pytest.fixture
async def async_client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP client for endpoints that use the database.

    It runs the app in the test's own event loop. (TestClient runs the app in another thread
    with its own loop, which asyncpg connections can't be shared across.)
    """
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# ---------------------------------------------------------------- auth fixtures
#
# Tests play the part of Cognito: they hold an RSA private key, sign tokens with it, and serve
# the matching public key as a JWKS through a fake HTTP transport. No network involved.


@pytest.fixture(scope="session")
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_jwk(key: rsa.RSAPrivateKey, kid: str) -> dict[str, Any]:
    jwk: dict[str, Any] = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    return jwk | {"kid": kid, "alg": "RS256", "use": "sig"}


TokenFactory = Callable[..., str]


@pytest.fixture
def make_token(signing_key: rsa.RSAPrivateKey) -> TokenFactory:
    """Build a Cognito-style access token. Pass claim overrides; None removes a claim."""

    def factory(*, kid: str = TEST_KID, key: Any = None, alg: str = "RS256", **claims: Any) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "sub": str(uuid.uuid4()),
            "iss": f"https://cognito-idp.us-east-1.amazonaws.com/{TEST_POOL_ID}",
            "client_id": TEST_CLIENT_ID,
            "token_use": "access",
            "scope": "aws.cognito.signin.user.admin",
            "iat": now,
            "exp": now + 3600,
        } | claims
        payload = {name: value for name, value in payload.items() if value is not None}
        return jwt.encode(payload, key or signing_key, algorithm=alg, headers={"kid": kid})

    return factory


class FakeJWKSEndpoint:
    """Stands in for Cognito's /.well-known/jwks.json and counts how often it's called."""

    def __init__(self, keys: list[dict[str, Any]]) -> None:
        self.keys = keys
        self.calls = 0
        self.fail = False

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        if self.fail:
            return httpx2.Response(500)
        return httpx2.Response(200, json={"keys": self.keys})


@pytest.fixture
def jwks_endpoint(signing_key: rsa.RSAPrivateKey) -> FakeJWKSEndpoint:
    return FakeJWKSEndpoint([public_jwk(signing_key, TEST_KID)])


@pytest.fixture
async def jwks_http(jwks_endpoint: FakeJWKSEndpoint) -> AsyncIterator[httpx2.AsyncClient]:
    transport = httpx2.MockTransport(jwks_endpoint.handler)
    async with httpx2.AsyncClient(transport=transport) as http:
        yield http


@pytest.fixture
def token_verifier(settings: Settings, jwks_http: httpx2.AsyncClient) -> CognitoTokenVerifier:
    jwks = JWKSCache(settings.cognito_jwks_url, jwks_http, ttl=3600, min_refresh_interval=60)
    assert settings.cognito_app_client_id
    return CognitoTokenVerifier(
        jwks, issuer=settings.cognito_issuer, client_id=settings.cognito_app_client_id
    )
