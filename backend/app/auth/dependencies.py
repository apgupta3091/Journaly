"""FastAPI dependencies for authentication.

Protect a route by asking for the current user:

    @router.get("/entries")
    async def list_entries(user: CurrentUser) -> ...

Every request then needs ``Authorization: Bearer <access token>``. Without a valid token the
route never runs and the client gets a 401.
"""

import logging
from typing import Annotated

import httpx2
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwks import JWKSCache, JWKSUnavailableError
from app.auth.tokens import (
    CognitoTokenVerifier,
    FakeTokenVerifier,
    InvalidTokenError,
    TokenVerifier,
)
from app.core.config import AuthMode, Settings
from app.db.session import get_db_session
from app.models import User
from app.services.users import get_or_create_user

logger = logging.getLogger(__name__)

# auto_error=False: we raise our own 401 (with the WWW-Authenticate header the HTTP spec asks
# for) instead of FastAPI's default 403. It also adds the "Authorize" button to /docs.
_bearer = HTTPBearer(auto_error=False)


def build_token_verifier(settings: Settings, http: httpx2.AsyncClient) -> TokenVerifier:
    """Called once at startup. The verifier (and its key cache) lives for the whole process."""
    if settings.auth_mode == AuthMode.FAKE:
        logger.warning("Fake auth is ON: bearer tokens are trusted as user IDs. Local use only.")
        return FakeTokenVerifier()
    if settings.cognito_app_client_id is None:  # the Settings validator already checks this
        raise RuntimeError("cognito_app_client_id is not set")
    jwks = JWKSCache(
        settings.cognito_jwks_url,
        http,
        ttl=settings.jwks_cache_ttl_seconds,
        min_refresh_interval=settings.jwks_min_refresh_interval_seconds,
    )
    return CognitoTokenVerifier(
        jwks, issuer=settings.cognito_issuer, client_id=settings.cognito_app_client_id
    )


def get_token_verifier(request: Request) -> TokenVerifier:
    verifier: TokenVerifier = request.app.state.token_verifier
    return verifier


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = await verifier.verify(credentials.credentials)
    except InvalidTokenError as exc:
        # The reason goes to our logs only. Clients just learn the token was not accepted.
        logger.info("Rejected bearer token: %s", exc)
        raise _unauthorized("Invalid or expired token") from exc
    except JWKSUnavailableError as exc:
        logger.error("Can't verify tokens: signing keys unavailable")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Authentication temporarily unavailable"
        ) from exc
    return await get_or_create_user(session, claims)


CurrentUser = Annotated[User, Depends(get_current_user)]
