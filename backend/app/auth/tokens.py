"""Turning a bearer token into a verified identity.

Two implementations share the ``TokenVerifier`` protocol:

- ``CognitoTokenVerifier`` checks real Cognito **access tokens**: RS256 signature against the
  cached JWKS, expiry, issuer (our user pool), ``token_use == "access"``, and ``client_id``
  (our app client). Access tokens are what AWS recommends for authorizing API calls. ID
  tokens describe the user to the *app* and aren't meant to be sent to APIs, so we reject them.
- ``FakeTokenVerifier`` (local/test only, see ``AuthMode.FAKE``) treats the token as the user
  ID, so you can call the API from curl or /docs without a Cognito pool.
"""

import logging
import re
from dataclasses import dataclass
from typing import Any, Protocol

import jwt

from app.auth.jwks import JWKSCache, UnknownSigningKeyError

logger = logging.getLogger(__name__)

# Same length limit as users.cognito_sub. Cognito subs are UUIDs (36 chars).
MAX_SUB_LENGTH = 64
MAX_EMAIL_LENGTH = 320
# Allow a little clock skew between Cognito and our servers when checking exp/iat.
CLOCK_SKEW_SECONDS = 30


class InvalidTokenError(Exception):
    """The token is missing, malformed, expired, or not meant for us. Maps to HTTP 401."""


@dataclass(frozen=True, slots=True)
class TokenClaims:
    sub: str
    # Cognito access tokens don't carry email by default, so it's often None.
    email: str | None = None


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> TokenClaims: ...


class CognitoTokenVerifier:
    def __init__(self, jwks: JWKSCache, *, issuer: str, client_id: str) -> None:
        self._jwks = jwks
        self._issuer = issuer
        self._client_id = client_id

    async def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError("malformed token") from exc

        # Check the algorithm before touching keys. Accepting whatever "alg" the token claims
        # is the classic JWT bug ("alg": "none", or HS256 signed with the public key).
        if header.get("alg") != "RS256":
            raise InvalidTokenError("unexpected signing algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise InvalidTokenError("token has no key ID")

        try:
            key = await self._jwks.get_key(kid)
        except UnknownSigningKeyError as exc:
            raise InvalidTokenError("unknown signing key") from exc
        # JWKSUnavailableError propagates: it's our problem (503), not a bad token.

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                issuer=self._issuer,
                leeway=CLOCK_SKEW_SECONDS,
                # Access tokens have no "aud"; client_id is checked below instead.
                options={
                    "require": ["exp", "iat", "iss", "sub", "token_use", "client_id"],
                    "verify_aud": False,
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise InvalidTokenError("token expired") from exc
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError(f"token rejected: {type(exc).__name__}") from exc

        if claims["token_use"] != "access":
            raise InvalidTokenError("not an access token")
        if claims["client_id"] != self._client_id:
            raise InvalidTokenError("token issued for a different app client")
        return _claims_from(claims)


# Letters, digits, "-" and "_" only, so a fake user ID is always a safe, readable string.
_FAKE_SUB = re.compile(rf"^[A-Za-z0-9_-]{{1,{MAX_SUB_LENGTH}}}$")


class FakeTokenVerifier:
    """Local/test only: ``Authorization: Bearer alice`` signs you in as user "alice"."""

    async def verify(self, token: str) -> TokenClaims:
        if not _FAKE_SUB.fullmatch(token):
            raise InvalidTokenError("fake tokens must match [A-Za-z0-9_-]{1,64}")
        return TokenClaims(sub=token, email=f"{token}@example.test")


def _claims_from(claims: dict[str, Any]) -> TokenClaims:
    sub = claims["sub"]
    if not isinstance(sub, str) or not 0 < len(sub) <= MAX_SUB_LENGTH:
        raise InvalidTokenError("invalid sub claim")
    email = claims.get("email")
    if not isinstance(email, str) or len(email) > MAX_EMAIL_LENGTH:
        email = None
    return TokenClaims(sub=sub, email=email)
