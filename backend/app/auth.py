"""Supabase JWT verification, shared by the REST routes and the WebSocket route.

Supabase now signs access tokens with asymmetric JWT signing keys (ES256 recommended, RS256
supported) published at `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`; the legacy shared
HS256 secret still works but is "no longer recommended". `verify_jwt` accepts both: the token's
header selects the path (ES256/RS256 → JWKS lookup by `kid`; HS256 → the legacy secret), so a
project can migrate and rotate keys without a code change. JWKS keys are cached in memory for
ten minutes, matching Supabase's own cache window.
"""

from __future__ import annotations

import asyncio
from typing import Any

import jwt
from jwt import PyJWKClient

ASYMMETRIC_ALGS = ("ES256", "RS256")
JWKS_PATH = "/auth/v1/.well-known/jwks.json"
JWKS_CACHE_S = 600


class AuthError(Exception):
    pass


NAME_MAX = 60  # AMI-32: a candidate name is 1-60 characters after trimming


def account_name(claims: dict[str, Any]) -> str | None:
    """The candidate's name from verified Supabase claims (`user_metadata.full_name`, else
    `name`); None when the account has none. AMI-32: the name is mandatory, so callers refuse
    to start an interview without it."""
    meta = claims.get("user_metadata") or {}
    if not isinstance(meta, dict):
        return None
    for key in ("full_name", "name"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:NAME_MAX]
    return None


def greeting_name(claims: dict[str, Any]) -> str | None:
    """AMI-36: the name the interviewer uses: `user_metadata.first_name` (written at sign-up),
    else the first word of the account name."""
    meta = claims.get("user_metadata") or {}
    if isinstance(meta, dict):
        first = meta.get("first_name")
        if isinstance(first, str) and first.strip():
            return " ".join(first.split())[:NAME_MAX]
    name = account_name(claims)
    return name.split()[0] if name else None


def valid_name(value: object) -> str | None:
    """A name typed in the dev room: trimmed, 1-60 characters, else None."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name if 0 < len(name) <= NAME_MAX else None


_jwk_clients: dict[str, PyJWKClient] = {}


def jwks_url_for(supabase_url: str) -> str:
    return supabase_url.rstrip("/") + JWKS_PATH


def _jwk_client(jwks_url: str) -> PyJWKClient:
    client = _jwk_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url, cache_keys=True, lifespan=JWKS_CACHE_S)
        _jwk_clients[jwks_url] = client
    return client


def reset_jwks_cache() -> None:
    """Drop cached JWKS clients (tests, or an urgent key revocation)."""
    _jwk_clients.clear()


DEFAULT_LEEWAY_S = 10.0  # mirrors Settings.JWT_LEEWAY_S


def verify_jwt(
    token: str, secret: str, jwks_url: str | None = None, *, leeway: float = DEFAULT_LEEWAY_S
) -> dict[str, Any]:
    """Verify a Supabase access token and return its claims.

    `secret` is the legacy HS256 JWT secret (may be empty once the project has migrated to
    signing keys); `jwks_url` enables the asymmetric path. At least one must be usable for the
    token's algorithm. Claims must carry aud 'authenticated' and a non-empty sub (the user id).
    `leeway` (seconds) tolerates clock skew on iat/nbf/exp: Supabase stamps iat with its own
    clock, and a backend a second behind it rejected fresh tokens (e2e bug 1).
    """
    if not token:
        raise AuthError("missing token")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise AuthError(f"malformed token: {e}") from e
    alg = str(header.get("alg") or "")
    try:
        if alg in ASYMMETRIC_ALGS:
            if not jwks_url:
                raise AuthError(f"{alg} token but no JWKS URL configured (set SUPABASE_URL)")
            key = _jwk_client(jwks_url).get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=[alg], audience="authenticated", leeway=leeway
            )
        elif alg == "HS256":
            if not secret:
                raise AuthError("HS256 token but SUPABASE_JWT_SECRET is not configured")
            claims = jwt.decode(
                token, secret, algorithms=["HS256"], audience="authenticated", leeway=leeway
            )
        else:
            raise AuthError(f"unsupported token algorithm {alg!r}")
    except jwt.PyJWTError as e:
        raise AuthError(str(e)) from e
    if not claims.get("sub"):
        raise AuthError("no sub")
    return claims


async def verify_jwt_async(
    token: str, secret: str, jwks_url: str | None, *, leeway: float = DEFAULT_LEEWAY_S
) -> dict[str, Any]:
    """Same as verify_jwt, off the event loop: the first JWKS fetch is a blocking HTTP call."""
    return await asyncio.to_thread(verify_jwt, token, secret, jwks_url, leeway=leeway)
