import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import Environment, Settings, get_settings
from app.db.session import get_db_session
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]

# A separate database so tests never touch your local dev data.
TEST_DATABASE_URL = os.environ.get(
    "JOURNALY_TEST_DATABASE_URL",
    "postgresql+asyncpg://journaly:journaly@localhost:5432/journaly_test",
)


# ---------------------------------------------------------------- app fixtures (no DB)


@pytest.fixture
def settings() -> Settings:
    return Settings(environment=Environment.TEST, database_url=TEST_DATABASE_URL)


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


@pytest.fixture
async def async_client(settings: Settings, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """HTTP client for endpoints that use the database.

    It runs the app in the test's own event loop. (TestClient runs the app in another thread
    with its own loop, which asyncpg connections can't be shared across.)
    """
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db_session] = lambda: db_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
