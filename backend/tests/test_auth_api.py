"""End to end through HTTP: bearer token -> verified claims -> user row -> /me."""

import httpx2
from httpx2 import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import build_token_verifier
from app.auth.tokens import CognitoTokenVerifier, FakeTokenVerifier
from app.core.config import AuthMode
from app.models import User
from tests.conftest import FakeJWKSEndpoint, TokenFactory, make_settings


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def count_users(session: AsyncSession, sub: str) -> int:
    count = await session.scalar(select(func.count()).where(User.cognito_sub == sub))
    return count or 0


async def test_missing_token_is_401(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_non_bearer_scheme_is_401(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/me", headers={"Authorization": "Basic dXNlcjpw"})

    assert response.status_code == 401


async def test_invalid_token_is_401_without_details(
    async_client: AsyncClient, make_token: TokenFactory
) -> None:
    response = await async_client.get("/api/v1/me", headers=bearer(make_token(token_use="id")))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or expired token"}
    assert "invalid_token" in response.headers["www-authenticate"]


async def test_first_request_creates_user(
    async_client: AsyncClient, make_token: TokenFactory, db_session: AsyncSession
) -> None:
    response = await async_client.get(
        "/api/v1/me", headers=bearer(make_token(sub="new-user", email="new@example.com"))
    )

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "new@example.com"
    assert body["timezone"] == "UTC"
    assert "cognito_sub" not in body  # internal identifier stays internal
    assert await count_users(db_session, "new-user") == 1


async def test_repeat_requests_reuse_the_same_user(
    async_client: AsyncClient, make_token: TokenFactory, db_session: AsyncSession
) -> None:
    first = await async_client.get("/api/v1/me", headers=bearer(make_token(sub="repeat")))
    second = await async_client.get("/api/v1/me", headers=bearer(make_token(sub="repeat")))

    assert first.json()["id"] == second.json()["id"]
    assert await count_users(db_session, "repeat") == 1


async def test_email_is_updated_from_token(
    async_client: AsyncClient, make_token: TokenFactory
) -> None:
    await async_client.get("/api/v1/me", headers=bearer(make_token(sub="mover", email="a@x.com")))
    response = await async_client.get(
        "/api/v1/me", headers=bearer(make_token(sub="mover", email="b@x.com"))
    )

    assert response.json()["email"] == "b@x.com"


async def test_token_without_email_keeps_stored_email(
    async_client: AsyncClient, make_token: TokenFactory
) -> None:
    await async_client.get("/api/v1/me", headers=bearer(make_token(sub="keep", email="k@x.com")))
    response = await async_client.get("/api/v1/me", headers=bearer(make_token(sub="keep")))

    assert response.json()["email"] == "k@x.com"


async def test_503_when_signing_keys_unavailable(
    async_client: AsyncClient, make_token: TokenFactory, jwks_endpoint: FakeJWKSEndpoint
) -> None:
    jwks_endpoint.fail = True

    response = await async_client.get("/api/v1/me", headers=bearer(make_token()))

    assert response.status_code == 503


async def test_build_token_verifier_picks_mode() -> None:
    async with httpx2.AsyncClient() as http:
        cognito = build_token_verifier(make_settings(), http)
        fake = build_token_verifier(make_settings(auth_mode=AuthMode.FAKE), http)

    assert isinstance(cognito, CognitoTokenVerifier)
    assert isinstance(fake, FakeTokenVerifier)
