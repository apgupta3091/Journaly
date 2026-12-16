from collections.abc import AsyncIterator

import httpx2
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.jwks import JWKSCache, JWKSUnavailableError, UnknownSigningKeyError
from tests.conftest import TEST_KID, FakeJWKSEndpoint, public_jwk

URL = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TestPool1/.well-known/jwks.json"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def cache(jwks_http: httpx2.AsyncClient, clock: FakeClock) -> AsyncIterator[JWKSCache]:
    yield JWKSCache(URL, jwks_http, ttl=3600, min_refresh_interval=60, clock=clock)


async def test_fetches_once_then_serves_from_cache(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint
) -> None:
    for _ in range(5):
        key = await cache.get_key(TEST_KID)

    assert key.key_id == TEST_KID
    assert jwks_endpoint.calls == 1


async def test_refetches_after_ttl(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint, clock: FakeClock
) -> None:
    await cache.get_key(TEST_KID)
    clock.now += 3600

    await cache.get_key(TEST_KID)

    assert jwks_endpoint.calls == 2


async def test_unknown_kid_triggers_refetch_for_key_rotation(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint, clock: FakeClock
) -> None:
    await cache.get_key(TEST_KID)
    # Cognito publishes a new key; a token signed with it arrives after the rate limit window.
    jwks_endpoint.keys.append(public_jwk(rsa.generate_private_key(65537, 2048), "rotated"))
    clock.now += 61

    key = await cache.get_key("rotated")

    assert key.key_id == "rotated"
    assert jwks_endpoint.calls == 2


async def test_unknown_kids_cannot_force_repeated_fetches(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint, clock: FakeClock
) -> None:
    await cache.get_key(TEST_KID)
    clock.now += 61

    for i in range(10):
        with pytest.raises(UnknownSigningKeyError):
            await cache.get_key(f"made-up-{i}")

    assert jwks_endpoint.calls == 2  # the initial fetch plus one refresh, not eleven


async def test_keeps_stale_keys_when_refresh_fails(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint, clock: FakeClock
) -> None:
    await cache.get_key(TEST_KID)
    jwks_endpoint.fail = True
    clock.now += 3600

    key = await cache.get_key(TEST_KID)

    assert key.key_id == TEST_KID
    assert jwks_endpoint.calls == 2


async def test_unavailable_when_no_keys_ever_loaded(
    cache: JWKSCache, jwks_endpoint: FakeJWKSEndpoint, clock: FakeClock
) -> None:
    jwks_endpoint.fail = True
    with pytest.raises(JWKSUnavailableError):
        await cache.get_key(TEST_KID)

    # With no keys at all, retry after a few seconds rather than the full refresh interval.
    jwks_endpoint.fail = False
    clock.now += 5
    assert (await cache.get_key(TEST_KID)).key_id == TEST_KID


async def test_ignores_keys_that_are_not_rsa_signing_keys(
    jwks_endpoint: FakeJWKSEndpoint, cache: JWKSCache
) -> None:
    ec_jwk = {"kty": "EC", "kid": "ec-key", "crv": "P-256", "x": "x", "y": "y"}
    rsa_enc = public_jwk(rsa.generate_private_key(65537, 2048), "enc-key") | {"use": "enc"}
    jwks_endpoint.keys.extend([ec_jwk, rsa_enc, {"kid": "junk"}, "not-a-dict"])  # type: ignore[list-item]

    assert (await cache.get_key(TEST_KID)).key_id == TEST_KID
    for kid in ("ec-key", "enc-key", "junk"):
        with pytest.raises(UnknownSigningKeyError):
            await cache.get_key(kid)
