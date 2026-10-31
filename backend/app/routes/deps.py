"""FastAPI dependencies shared by the REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth import AuthError, verify_jwt_async
from app.config import get_settings

_bearer = HTTPBearer(auto_error=False)
BearerDep = Depends(_bearer)


async def current_claims(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = BearerDep,
) -> dict[str, Any]:
    """The verified Supabase token's claims. AMI-56: the user id goes on `request.state` for
    the [http] line (the 401 reason reaches it as the response's `detail`)."""
    if creds is None:
        raise HTTPException(401, "missing bearer token")
    s = get_settings()
    try:
        claims = await verify_jwt_async(
            creds.credentials,
            s.SUPABASE_JWT_SECRET,
            s.supabase_jwks_url or None,
            leeway=s.JWT_LEEWAY_S,
        )
    except AuthError as e:
        raise HTTPException(401, f"invalid token: {e}") from e
    request.state.user_id = str(claims["sub"])
    return claims


ClaimsDep = Depends(current_claims)


async def current_user_id(claims: dict[str, Any] = ClaimsDep) -> str:
    return str(claims["sub"])
