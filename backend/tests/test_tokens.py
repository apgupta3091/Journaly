"""Token verification: every way a token can be wrong should be rejected."""

import base64
import hashlib
import hmac
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.tokens import CognitoTokenVerifier, FakeTokenVerifier, InvalidTokenError
from tests.conftest import TEST_KID, TokenFactory


def _b64(data: str | bytes) -> str:
    raw = data.encode() if isinstance(data, str) else data
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


async def test_valid_access_token(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    claims = await token_verifier.verify(make_token(sub="user-123", email="ana@example.com"))

    assert claims.sub == "user-123"
    assert claims.email == "ana@example.com"


async def test_email_is_optional(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    claims = await token_verifier.verify(make_token(sub="user-123"))

    assert claims.email is None


@pytest.mark.parametrize(
    ("claims", "case"),
    [
        ({"exp": int(time.time()) - 120}, "expired"),
        ({"iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_OtherPool"}, "other pool"),
        ({"client_id": "some-other-app"}, "other app client"),
        ({"token_use": "id"}, "ID token instead of access token"),
        ({"sub": None}, "missing sub"),
        ({"exp": None}, "missing exp"),
        ({"client_id": None}, "missing client_id"),
        ({"sub": "x" * 65}, "sub longer than the DB column"),
    ],
)
async def test_rejects_bad_claims(
    token_verifier: CognitoTokenVerifier,
    make_token: TokenFactory,
    claims: dict[str, object],
    case: str,
) -> None:
    with pytest.raises(InvalidTokenError):
        await token_verifier.verify(make_token(**claims))


async def test_allows_small_clock_skew(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    claims = await token_verifier.verify(make_token(sub="u", exp=int(time.time()) - 10))

    assert claims.sub == "u"


async def test_rejects_token_signed_by_another_key(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    with pytest.raises(InvalidTokenError):
        await token_verifier.verify(make_token(key=attacker_key))


async def test_rejects_unknown_key_id(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    with pytest.raises(InvalidTokenError):
        await token_verifier.verify(make_token(kid="not-a-cognito-key"))


async def test_rejects_alg_none(
    token_verifier: CognitoTokenVerifier, make_token: TokenFactory
) -> None:
    payload = jwt.decode(make_token(sub="attacker"), options={"verify_signature": False})
    header = {"alg": "none", "kid": TEST_KID, "typ": "JWT"}
    unsigned = f"{_b64(json.dumps(header))}.{_b64(json.dumps(payload))}."

    with pytest.raises(InvalidTokenError, match="algorithm"):
        await token_verifier.verify(unsigned)


async def test_rejects_hs256_signed_with_public_key(
    token_verifier: CognitoTokenVerifier,
    make_token: TokenFactory,
    signing_key: rsa.RSAPrivateKey,
) -> None:
    """Algorithm confusion: an attacker signs with HMAC, using our *public* key as the secret.

    A verifier that trusts the token's "alg" header would accept this.
    """
    public_pem = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    header = {"alg": "HS256", "kid": TEST_KID, "typ": "JWT"}
    payload = jwt.decode(make_token(sub="attacker"), options={"verify_signature": False})
    # PyJWT refuses to HMAC-sign with a PEM key (for exactly this reason), so forge by hand.
    signing_input = f"{_b64(json.dumps(header))}.{_b64(json.dumps(payload))}"
    signature = hmac.new(public_pem, signing_input.encode(), hashlib.sha256).digest()
    token = f"{signing_input}.{_b64(signature)}"

    with pytest.raises(InvalidTokenError, match="algorithm"):
        await token_verifier.verify(token)


@pytest.mark.parametrize("token", ["", "garbage", "a.b.c", "Bearer x"])
async def test_rejects_malformed_tokens(token_verifier: CognitoTokenVerifier, token: str) -> None:
    with pytest.raises(InvalidTokenError):
        await token_verifier.verify(token)


async def test_fake_verifier_uses_token_as_user_id() -> None:
    claims = await FakeTokenVerifier().verify("alice")

    assert claims.sub == "alice"
    assert claims.email == "alice@example.test"


@pytest.mark.parametrize("token", ["", "has space", "a/b", "x" * 65])
async def test_fake_verifier_rejects_odd_ids(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        await FakeTokenVerifier().verify(token)
