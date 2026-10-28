import time

import jwt
import pytest

from app.auth import AuthError, verify_jwt

SECRET = "jwt-test-secret"  # obviously fake, < 16 chars (CLAUDE.md rule 1)


def token(**over: object) -> str:
    claims = {"sub": "user-1", "aud": "authenticated", "exp": int(time.time()) + 60, **over}
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_valid_token_returns_claims() -> None:
    assert verify_jwt(token(), SECRET)["sub"] == "user-1"


@pytest.mark.parametrize(
    "bad",
    [
        lambda: jwt.encode({"sub": "u", "aud": "authenticated"}, "other-secret-x", "HS256"),
        lambda: token(aud="anon"),
        lambda: token(exp=int(time.time()) - 10),
        lambda: token(sub=""),
        lambda: "not-a-jwt",
    ],
)
def test_invalid_tokens_raise(bad) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AuthError):
        verify_jwt(bad(), SECRET)


def test_missing_secret_raises() -> None:
    with pytest.raises(AuthError):
        verify_jwt(token(), "")


# ---- asymmetric signing keys (Supabase's current recommendation) --------------------
from types import SimpleNamespace  # noqa: E402

from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

import app.auth as authmod  # noqa: E402

JWKS_URL = "https://example.test/auth/v1/.well-known/jwks.json"


@pytest.fixture
def es256(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Generate a P-256 key at runtime (never stored) and serve its public half as the JWKS."""
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key()

    class FakeJwkClient:
        calls = 0

        def __init__(self, url: str, **_: object) -> None:
            assert url == JWKS_URL

        def get_signing_key_from_jwt(self, tok: str) -> SimpleNamespace:
            FakeJwkClient.calls += 1
            assert jwt.get_unverified_header(tok)["kid"] == "key-1"
            return SimpleNamespace(key=public)

    authmod.reset_jwks_cache()
    monkeypatch.setattr(authmod, "PyJWKClient", FakeJwkClient)
    yield private, FakeJwkClient
    authmod.reset_jwks_cache()


def es_token(private, **over: object) -> str:  # type: ignore[no-untyped-def]
    claims = {"sub": "user-9", "aud": "authenticated", "exp": int(time.time()) + 60, **over}
    return jwt.encode(claims, private, algorithm="ES256", headers={"kid": "key-1"})


def test_es256_token_verified_via_jwks(es256) -> None:  # type: ignore[no-untyped-def]
    private, fake = es256
    assert verify_jwt(es_token(private), "", JWKS_URL)["sub"] == "user-9"
    verify_jwt(es_token(private), "", JWKS_URL)
    assert fake.calls == 2  # the client object is cached; key caching is PyJWKClient's job


def test_es256_without_jwks_url_is_rejected(es256) -> None:  # type: ignore[no-untyped-def]
    private, _ = es256
    with pytest.raises(AuthError):
        verify_jwt(es_token(private), SECRET, None)


def test_es256_bad_audience_rejected(es256) -> None:  # type: ignore[no-untyped-def]
    private, _ = es256
    with pytest.raises(AuthError):
        verify_jwt(es_token(private, aud="anon"), "", JWKS_URL)


def test_hs256_still_accepted_alongside_jwks(es256) -> None:  # type: ignore[no-untyped-def]
    assert verify_jwt(token(), SECRET, JWKS_URL)["sub"] == "user-1"


def test_unsupported_algorithm_rejected() -> None:
    none_tok = jwt.encode({"sub": "u", "aud": "authenticated"}, key=None, algorithm="none")
    with pytest.raises(AuthError):
        verify_jwt(none_tok, SECRET, JWKS_URL)


async def test_async_wrapper_runs_off_loop() -> None:
    assert (await authmod.verify_jwt_async(token(), SECRET, None))["sub"] == "user-1"


# ---- clock skew (e2e bug 1) ------------------------------------------------------------


def test_token_issued_slightly_in_the_future_is_accepted_with_default_leeway() -> None:
    # Supabase stamps iat with its own clock; this machine ran ~1 s behind it.
    tok = token(iat=int(time.time()) + 5)
    assert verify_jwt(tok, SECRET)["sub"] == "user-1"


def test_zero_leeway_rejects_a_future_iat() -> None:
    with pytest.raises(AuthError, match="not yet valid"):
        verify_jwt(token(iat=int(time.time()) + 5), SECRET, leeway=0)


def test_expired_beyond_leeway_still_rejected() -> None:
    with pytest.raises(AuthError):
        verify_jwt(token(exp=int(time.time()) - 60), SECRET)
