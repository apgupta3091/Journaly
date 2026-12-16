"""In-memory cache of Cognito's public signing keys (the JWKS).

Cognito signs tokens with a private RSA key and publishes the matching public keys at
``<issuer>/.well-known/jwks.json``. Each token header names its key with ``kid``. We fetch
the key set once, cache it, and refetch when:

- the cache is older than ``ttl`` (so retired keys eventually stop being accepted), or
- a token names a ``kid`` we don't have (Cognito rotated keys), but at most once every
  ``min_refresh_interval``. Without that limit, anyone could make every request call Cognito
  just by sending tokens with made-up key IDs.

If Cognito is unreachable we keep using the keys we already have, so a short outage on their
side doesn't log every user out.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx2
from jwt import PyJWK
from jwt.exceptions import PyJWKError

logger = logging.getLogger(__name__)

NO_KEYS_RETRY_INTERVAL = 5.0  # seconds


class UnknownSigningKeyError(Exception):
    """The token names a key ID that isn't in the (freshly checked) key set."""


class JWKSUnavailableError(Exception):
    """We have no usable keys and couldn't fetch any. A server problem, not the client's."""


class JWKSCache:
    def __init__(
        self,
        url: str,
        http: httpx2.AsyncClient,
        *,
        ttl: float,
        min_refresh_interval: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._http = http
        self._ttl = ttl
        self._min_refresh_interval = min_refresh_interval
        self._clock = clock
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None  # last successful fetch
        self._attempted_at: float | None = None  # last fetch attempt, successful or not
        # Many requests can miss the cache at once (e.g. right after startup). The lock
        # makes them wait for a single fetch instead of each calling Cognito.
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str) -> PyJWK:
        if not self._needs_refresh(kid):
            return self._keys[kid]

        async with self._lock:
            # Another request may have refreshed while we waited for the lock.
            if self._needs_refresh(kid) and self._may_attempt_refresh():
                await self._refresh()

        if kid in self._keys:
            return self._keys[kid]
        if self._fetched_at is None:
            raise JWKSUnavailableError("no signing keys available")
        raise UnknownSigningKeyError(kid)

    def _needs_refresh(self, kid: str) -> bool:
        if self._fetched_at is None or kid not in self._keys:
            return True
        return self._clock() - self._fetched_at >= self._ttl

    def _may_attempt_refresh(self) -> bool:
        if self._attempted_at is None:
            return True
        interval = self._min_refresh_interval
        if self._fetched_at is None:
            # Never loaded any keys (e.g. Cognito was unreachable at startup). Every request
            # is failing until we do, so retry sooner.
            interval = min(interval, NO_KEYS_RETRY_INTERVAL)
        return self._clock() - self._attempted_at >= interval

    async def _refresh(self) -> None:
        self._attempted_at = self._clock()
        try:
            response = await self._http.get(self._url)
            response.raise_for_status()
            keys = _parse_key_set(response.json())
        except (httpx2.HTTPError, ValueError) as exc:
            # Keep serving the keys we have. Log without the response body.
            logger.warning("Fetching JWKS from %s failed: %s", self._url, type(exc).__name__)
            return
        if not keys:
            logger.warning("JWKS from %s contained no usable RS256 signing keys", self._url)
            return
        self._keys = keys
        self._fetched_at = self._attempted_at
        logger.info("Loaded %d signing key(s) from %s", len(keys), self._url)


def _parse_key_set(payload: Any) -> dict[str, PyJWK]:
    """Keep only RSA signing keys for RS256 (what Cognito uses). Skip anything odd."""
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise ValueError("JWKS response is not a key set")
    keys: dict[str, PyJWK] = {}
    for jwk in payload["keys"]:
        if not isinstance(jwk, dict):
            continue
        kid = jwk.get("kid")
        if not isinstance(kid, str) or jwk.get("kty") != "RSA" or jwk.get("use", "sig") != "sig":
            continue
        try:
            keys[kid] = PyJWK(jwk, algorithm="RS256")
        except PyJWKError:
            continue
    return keys
