"""AMI-53: the settings a deployment needs to reach browsers on other networks.

- `CORS_ORIGINS`: the browser origins allowed to call the REST API (comma-separated).
- `ICE_SERVERS`: the STUN/TURN servers for WebRTC, a JSON list of `{urls, username?,
  credential?}`. aiortc gathers its candidates with them, and `GET /api/rtc/config` hands the
  same list to the browser, so TURN credentials can later be issued server-side instead of
  sitting in the frontend bundle. Empty means Google's public STUN in production (the VM sits
  behind GCP's 1:1 NAT and only sees its private IP; STUN gives it the public one) and none
  locally (frontend and backend on one machine, as before).
- `ENV=production` refuses settings that must never reach users (`DEV_ROOM=1`, `LM_FAKE=1`).

Nothing here logs or echoes a credential: errors name the field, never the value.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

if TYPE_CHECKING:
    from app.config import Settings

GOOGLE_STUN = "stun:stun.l.google.com:19302"
_ORIGIN = re.compile(r"^(https?)://([A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*)(:\d{1,5})?$")
# The schemes aiortc (aioice) understands; `?transport=` only on TURN.
_ICE_URL = re.compile(
    r"^(?P<scheme>stun|turns?):(?P<host>[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(:(?P<port>\d{1,5}))?"
    r"(\?transport=(?P<transport>udp|tcp))?$"
)


class IceServer(BaseModel):
    """One RTCIceServer, as the browser and aiortc both take it."""

    model_config = ConfigDict(extra="forbid")

    urls: list[str]
    username: str | None = None
    credential: str | None = None

    @field_validator("urls", mode="before")
    @classmethod
    def _urls(cls, v: Any) -> Any:
        items = [v] if isinstance(v, str) else v
        if not isinstance(items, list) or not items:
            raise ValueError("urls must be a URL or a non-empty list of URLs")
        for u in items:
            m = _ICE_URL.match(u) if isinstance(u, str) else None
            if m is None:
                raise ValueError("each url must look like stun:host:port or turn:host:port")
            if m["scheme"] == "stun" and m["transport"]:
                raise ValueError("a stun: url takes no ?transport=")
        return items

    @model_validator(mode="after")
    def _turn_credentials(self) -> IceServer:
        if any(u.startswith("turn") for u in self.urls) and not (self.username and self.credential):
            raise ValueError("a turn: server needs username and credential")
        return self

    def browser(self) -> dict[str, Any]:
        """The RTCIceServer dict for `new RTCPeerConnection({iceServers})`."""
        out: dict[str, Any] = {"urls": list(self.urls)}
        if self.username is not None:
            out["username"] = self.username
        if self.credential is not None:
            out["credential"] = self.credential
        return out


def is_production(settings: Settings) -> bool:
    return settings.ENV.strip().lower() == "production"


def parse_origins(raw: str, *, production: bool) -> list[str]:
    """`CORS_ORIGINS`: comma-separated origins (scheme://host[:port], no path), de-duplicated.
    No wildcard; production allows https only."""
    out: list[str] = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        m = _ORIGIN.match(origin)
        if m is None:
            raise ValueError(
                f"CORS_ORIGINS: {origin!r} is not an origin like https://app.pages.dev "
                "(scheme and host only; no '*', no path)"
            )
        if production and m.group(1) != "https":
            raise ValueError(f"CORS_ORIGINS: {origin!r} must use https in production")
        if origin not in out:
            out.append(origin)
    if production and not out:
        raise ValueError("CORS_ORIGINS must name the frontend's origin in production")
    return out


@lru_cache
def parse_ice_servers(raw: str, *, production: bool) -> tuple[IceServer, ...]:
    """`ICE_SERVERS`, validated; empty = Google STUN in production, none locally."""
    text = raw.strip()
    if not text:
        return (IceServer(urls=[GOOGLE_STUN]),) if production else ()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("ICE_SERVERS is not valid JSON (a list of {urls, ...})") from None
    if not isinstance(data, list):
        raise ValueError("ICE_SERVERS must be a JSON list of {urls, username?, credential?}")
    servers: list[IceServer] = []
    for i, item in enumerate(data):
        try:
            servers.append(IceServer.model_validate(item))
        except ValidationError as e:
            # The values may hold a TURN credential: report where and why, never what.
            why = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'server'}: {err['msg']}"
                for err in e.errors(include_input=False, include_url=False)
            )
            raise ValueError(f"ICE_SERVERS[{i}]: {why}") from None
    return tuple(servers)


def cors_origins(settings: Settings) -> list[str]:
    return parse_origins(settings.CORS_ORIGINS, production=is_production(settings))


def ice_servers(settings: Settings) -> tuple[IceServer, ...]:
    return parse_ice_servers(settings.ICE_SERVERS, production=is_production(settings))


def ice_hosts(servers: tuple[IceServer, ...] | list[IceServer]) -> list[str]:
    """For logs: each server's scheme:host[:port], and whether it carries credentials (never
    the credentials themselves)."""
    out: list[str] = []
    for s in servers:
        for u in s.urls:
            m = _ICE_URL.match(u)
            assert m is not None  # validated
            host = f"{m['scheme']}:{m['host']}" + (f":{m['port']}" if m["port"] else "")
            out.append(host + (" (with credentials)" if s.username or s.credential else ""))
    return out


def startup_checks(settings: Settings) -> list[str]:
    """Raises RuntimeError on settings that must not run in production, and ValueError on an
    unparsable CORS_ORIGINS / ICE_SERVERS. Returns the lines to log at startup."""
    production = is_production(settings)
    if production:
        refused = [
            name
            for name, on in (("DEV_ROOM=1", settings.DEV_ROOM), ("LM_FAKE=1", settings.LM_FAKE))
            if on
        ]
        if refused:
            raise RuntimeError(
                f"ENV=production refuses {' and '.join(refused)}: the dev room has no auth and "
                "the fake LM is for tests. Unset them in the production env file."
            )
    origins = cors_origins(settings)
    hosts = ice_hosts(ice_servers(settings))

    def on(flag: bool) -> str:
        return "on" if flag else "off"

    env = "production" if production else settings.ENV.strip() or "development"
    cap = settings.MAX_CONCURRENT_INTERVIEWS
    return [
        f"env={env} dev_room={on(settings.DEV_ROOM)} lm_fake={on(settings.LM_FAKE)} "
        f"max_concurrent_interviews={cap if cap > 0 else 'unlimited'}",
        f"cors origins: {', '.join(origins) or '(none)'}",
        f"ice servers: {', '.join(hosts) or '(none: host candidates only)'}",
        f"interview logs: {settings.LOG_DIR}/interviews/"
        + ("" if settings.INTERVIEW_LOGS else " (off: INTERVIEW_LOGS=0)"),
    ]
