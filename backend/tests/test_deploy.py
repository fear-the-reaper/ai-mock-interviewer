"""AMI-53: what the deployment needs: CORS_ORIGINS and ICE_SERVERS from env, GET /api/rtc/config,
the production refusals, and aiortc gathering a server-reflexive candidate through STUN behind a
1:1 NAT. Everything is local: the STUN server is a fake on this machine that answers like a NAT
in front of the VM; no cloud, Gemini or Live calls."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from aioice import stun
from aioice.ice import get_host_addresses
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from fastapi.testclient import TestClient

from app import rtc as rtc_mod
from app.call import Call, InactivityClock
from app.config import Settings, get_settings
from app.netconfig import (
    GOOGLE_STUN,
    ice_hosts,
    parse_ice_servers,
    parse_origins,
    startup_checks,
)
from tests.test_api import bearer, client, db  # noqa: F401  (fixtures)

BACKEND = Path(__file__).resolve().parents[1]
PUBLIC_IP = "203.0.113.10"  # TEST-NET-3: the VM's external address as the NAT maps it
TURN = {"urls": "turn:turn.example.org:3478", "username": "u-fake", "credential": "c-fake"}


def settings(**env: Any) -> Settings:
    """Settings from these values (no .env file; DEV_ROOM and LM_FAKE off unless given, since
    the test environment sets LM_FAKE=1)."""
    return Settings(_env_file=None, **{"DEV_ROOM": False, "LM_FAKE": False, **env})  # type: ignore[call-arg]


# ---- CORS_ORIGINS ------------------------------------------------------------------------------


def test_cors_default_keeps_the_local_dev_origins() -> None:
    s = settings()
    assert parse_origins(s.CORS_ORIGINS, production=False) == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_cors_origins_are_trimmed_deduplicated_and_validated() -> None:
    raw = " https://ami.pages.dev/ , https://ami.pages.dev,http://localhost:5173 ,, "
    assert parse_origins(raw, production=False) == [
        "https://ami.pages.dev",
        "http://localhost:5173",
    ]
    for bad in ("*", "https://ami.pages.dev/app", "ami.pages.dev", "ftp://x.dev", "https://"):
        with pytest.raises(ValueError, match="CORS_ORIGINS"):
            parse_origins(bad, production=False)


def test_cors_in_production_is_https_and_not_empty() -> None:
    assert parse_origins("https://ami.pages.dev", production=True) == ["https://ami.pages.dev"]
    with pytest.raises(ValueError, match="https in production"):
        parse_origins("http://ami.pages.dev", production=True)
    with pytest.raises(ValueError, match="must name"):
        parse_origins(" ", production=True)


# ---- ICE_SERVERS -------------------------------------------------------------------------------


def test_ice_default_is_google_stun_in_production_and_none_locally() -> None:
    assert parse_ice_servers("", production=False) == ()
    [stun_server] = parse_ice_servers("", production=True)
    assert stun_server.browser() == {"urls": [GOOGLE_STUN]}


def test_ice_servers_parse_stun_and_turn() -> None:
    raw = json.dumps([{"urls": "stun:stun.example.org:3478"}, TURN])
    servers = parse_ice_servers(raw, production=True)
    assert [s.browser() for s in servers] == [
        {"urls": ["stun:stun.example.org:3478"]},
        {"urls": [TURN["urls"]], "username": "u-fake", "credential": "c-fake"},
    ]
    assert ice_hosts(servers) == [
        "stun:stun.example.org:3478",
        "turn:turn.example.org:3478 (with credentials)",
    ]
    tcp = parse_ice_servers(
        json.dumps([{**TURN, "urls": ["turn:t.example.org:443?transport=tcp"]}]), production=False
    )
    assert ice_hosts(tcp) == ["turn:t.example.org:443 (with credentials)"]


@pytest.mark.parametrize(
    "raw, why",
    [
        ("not json", "not valid JSON"),
        ('{"urls": "stun:x.org"}', "must be a JSON list"),
        ('[{"urls": "http://x.org"}]', "stun:host:port"),
        ('[{"urls": []}]', "non-empty"),
        ('[{"urls": "stun:x.org?transport=udp"}]', "no ?transport="),
        ('[{"urls": "turn:x.org", "username": "u-fake"}]', "needs username and credential"),
        ('[{"urls": "stun:x.org", "secret": "s-fake"}]', "Extra inputs"),
    ],
)
def test_bad_ice_servers_are_refused_without_echoing_values(raw: str, why: str) -> None:
    with pytest.raises(ValueError) as e:
        parse_ice_servers(raw, production=False)
    assert why in str(e.value)
    assert "u-fake" not in str(e.value) and "s-fake" not in str(e.value)


def test_startup_log_names_origins_and_ice_hosts_but_no_credentials() -> None:
    s = settings(
        ENV="production",
        CORS_ORIGINS="https://ami.pages.dev",
        ICE_SERVERS=json.dumps([{"urls": GOOGLE_STUN}, TURN]),
        LOG_DIR="/app/logs",
    )
    lines = "\n".join(startup_checks(s))
    assert "env=production dev_room=off lm_fake=off" in lines
    assert "cors origins: https://ami.pages.dev" in lines
    assert "stun:stun.l.google.com:19302" in lines and "turn:turn.example.org:3478" in lines
    assert "u-fake" not in lines and "c-fake" not in lines
    assert "interview logs: /app/logs/interviews/" in lines


# ---- production refusals -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "env, refused",
    [({"DEV_ROOM": True}, "DEV_ROOM=1"), ({"LM_FAKE": True}, "LM_FAKE=1")],
)
def test_production_refuses_the_dev_room_and_the_fake_lm(env: dict, refused: str) -> None:
    with pytest.raises(RuntimeError, match=refused):
        startup_checks(settings(ENV="production", CORS_ORIGINS="https://a.pages.dev", **env))
    startup_checks(settings(**env))  # fine locally


def _import_main(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Import app.main in a fresh interpreter, outside backend/ so backend/.env is not read."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("LM_", "DEV_", "ENV"))}
    clean.update(PYTHONPATH=str(BACKEND), LOG_DIR=str(tmp_path / "logs"), **env)
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app)\n"  # no `with`: the lifespan (model warm-up) does not run
        "r = c.options('/api/questions', headers={'Origin': 'https://ami.pages.dev',"
        " 'Access-Control-Request-Method': 'GET'})\n"
        "print('allow', r.headers.get('access-control-allow-origin'))\n"
        "print('docs', c.get('/docs').status_code, 'health', c.get('/health').json())\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_server_refuses_to_start_with_the_dev_room_in_production(tmp_path: Path) -> None:
    r = _import_main(tmp_path, ENV="production", DEV_ROOM="1", CORS_ORIGINS="https://a.pages.dev")
    assert r.returncode != 0
    assert "ENV=production refuses DEV_ROOM=1" in r.stderr


def test_production_app_allows_only_its_origin_and_serves_no_docs(tmp_path: Path) -> None:
    r = _import_main(tmp_path, ENV="production", CORS_ORIGINS="https://ami.pages.dev")
    assert r.returncode == 0, r.stderr
    assert "allow https://ami.pages.dev" in r.stdout
    assert "docs 404 health {'status': 'ok'}" in r.stdout
    assert "cors origins: https://ami.pages.dev" in r.stderr + r.stdout  # the startup log
    assert "ice servers: stun:stun.l.google.com:19302" in r.stderr + r.stdout
    other = _import_main(tmp_path, ENV="production", CORS_ORIGINS="https://other.pages.dev")
    assert other.returncode == 0 and "allow None" in other.stdout  # not an allowed origin
    local = _import_main(tmp_path)
    assert local.returncode == 0, local.stderr
    assert "allow None" in local.stdout and "docs 200" in local.stdout  # localhost only


# ---- GET /api/rtc/config -----------------------------------------------------------------------


def test_rtc_config_needs_a_token_and_returns_the_browsers_list(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert client.get("/api/rtc/config").status_code == 401
    r = client.get("/api/rtc/config", headers=bearer())
    assert r.status_code == 200 and r.json() == {"ice_servers": []}  # local default
    assert r.headers["cache-control"] == "no-store"
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://ami.pages.dev")
    get_settings.cache_clear()
    assert client.get("/api/rtc/config", headers=bearer()).json() == {
        "ice_servers": [{"urls": [GOOGLE_STUN]}]
    }
    monkeypatch.setenv("ICE_SERVERS", json.dumps([TURN]))
    get_settings.cache_clear()
    assert client.get("/api/rtc/config", headers=bearer()).json() == {
        "ice_servers": [{"urls": [TURN["urls"]], "username": "u-fake", "credential": "c-fake"}]
    }


# ---- aiortc ------------------------------------------------------------------------------------


def _call() -> Call:
    return Call("i1", "u1", InactivityClock(60, 120))


async def test_aiortc_peer_is_built_with_the_configured_ice_servers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[RTCConfiguration | None] = []

    class FakePeer:
        def __init__(self, configuration: RTCConfiguration | None = None) -> None:
            seen.append(configuration)

        def addTrack(self, track: Any) -> None: ...

        def on(self, _event: str) -> Any:
            return lambda f: f

    monkeypatch.setattr(rtc_mod, "RTCPeerConnection", FakePeer)
    rtc_mod.RtcPeer(_call())
    assert seen[-1] is not None and seen[-1].iceServers == []  # local: host candidates only
    monkeypatch.setenv("ICE_SERVERS", json.dumps([{"urls": GOOGLE_STUN}, TURN]))
    get_settings.cache_clear()
    rtc_mod.RtcPeer(_call())
    got = [(s.urls, s.username, s.credential) for s in seen[-1].iceServers]  # type: ignore[union-attr]
    assert got == [([GOOGLE_STUN], None, None), ([TURN["urls"]], "u-fake", "c-fake")]


class FakeNatStun(asyncio.DatagramProtocol):
    """A STUN server that sees every client as PUBLIC_IP, with the client's own port (GCP's
    1:1 NAT keeps ports). `fail` answers every binding request with an error instead."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requests = 0
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        req = stun.parse_message(data)
        self.requests += 1
        resp = stun.Message(
            message_method=stun.Method.BINDING,
            message_class=stun.Class.ERROR if self.fail else stun.Class.RESPONSE,
            transaction_id=req.transaction_id,
        )
        if self.fail:
            resp.attributes["ERROR-CODE"] = (400, "Bad Request")
        else:
            resp.attributes["XOR-MAPPED-ADDRESS"] = (PUBLIC_IP, addr[1])
        assert self.transport is not None
        self.transport.sendto(bytes(resp), addr)


async def _gather_through(
    monkeypatch: pytest.MonkeyPatch, server: FakeNatStun
) -> tuple[str, rtc_mod.RtcPeer, RTCPeerConnection, asyncio.DatagramTransport]:
    addresses = get_host_addresses(use_ipv4=True, use_ipv6=False)
    if not addresses:
        pytest.skip("no non-loopback IPv4 address to gather host candidates on")
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: server, local_addr=("0.0.0.0", 0))
    port = transport.get_extra_info("sockname")[1]
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://ami.pages.dev")
    monkeypatch.setenv("ICE_SERVERS", json.dumps([{"urls": f"stun:{addresses[0]}:{port}"}]))
    get_settings.cache_clear()
    browser = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # the fake browser
    browser.addTransceiver("audio", direction="sendrecv")
    await browser.setLocalDescription(await browser.createOffer())
    peer = rtc_mod.RtcPeer(_call())
    answer = await peer.answer(browser.localDescription.sdp)
    await browser.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
    return answer, peer, browser, transport


async def test_aiortc_gathers_a_server_reflexive_candidate_behind_a_1to1_nat(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.rtc")
    server = FakeNatStun()
    answer, peer, browser, transport = await _gather_through(monkeypatch, server)
    try:
        types = rtc_mod.candidate_types(answer)
        assert types.get("host", 0) >= 1 and types.get("srflx", 0) >= 1, types
        srflx = [ln for ln in answer.splitlines() if "typ srflx" in ln]
        assert all(f" {PUBLIC_IP} " in ln and " raddr " in ln for ln in srflx)  # public + private
        assert server.requests >= 1
        msgs = [r.getMessage() for r in caplog.records]
        line = next(m for m in msgs if "local ICE candidates" in m)
        assert "srflx=" in line and "host=" in line and PUBLIC_IP not in line
        assert not any("no server-reflexive" in m for m in msgs)
    finally:
        await peer.close()
        await browser.close()
        transport.close()


async def test_no_server_reflexive_candidate_is_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.rtc")
    server = FakeNatStun(fail=True)
    answer, peer, browser, transport = await _gather_through(monkeypatch, server)
    try:
        assert "srflx" not in rtc_mod.candidate_types(answer)
        assert any("no server-reflexive" in r.getMessage() for r in caplog.records)
    finally:
        await peer.close()
        await browser.close()
        transport.close()


def test_candidate_types_counts_sdp_lines() -> None:
    sdp = (
        "v=0\r\n"
        "a=candidate:1 1 udp 2130706431 10.128.0.2 40001 typ host\r\n"
        "a=candidate:2 1 udp 1694498815 203.0.113.10 40001 typ srflx"
        " raddr 10.128.0.2 rport 40001\r\n"
        "a=candidate:3 1 udp 16777215 198.51.100.7 3478 typ relay raddr 0.0.0.0 rport 0\r\n"
        "a=end-of-candidates\r\n"
    )
    assert rtc_mod.candidate_types(sdp) == {"host": 1, "srflx": 1, "relay": 1}


async def test_ice_probe_reports_the_server_reflexive_candidate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The owner's check on the VM (`python -m app.ice_probe`), against the fake NAT."""
    from app.ice_probe import probe

    addresses = get_host_addresses(use_ipv4=True, use_ipv6=False)
    if not addresses:
        pytest.skip("no non-loopback IPv4 address to gather host candidates on")
    server = FakeNatStun()
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: server, local_addr=("0.0.0.0", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    monkeypatch.setenv("ICE_SERVERS", json.dumps([{"urls": f"stun:{addresses[0]}:{port}"}]))
    get_settings.cache_clear()
    try:
        assert await probe() == 0
    finally:
        transport.close()
    out = capsys.readouterr().out
    assert f"ice servers: stun:{addresses[0]}:{port}" in out
    assert f"srflx  udp {PUBLIC_IP}:" in out and out.rstrip().endswith("reach this VM")


# ---- the image and Caddy (AMI-55, BUGS #19) ----------------------------------------------------

DEPLOY = BACKEND.parent / "deploy"


def test_uvicorn_trusts_x_forwarded_for_from_caddy_on_localhost_only() -> None:
    cmd = (DEPLOY / "Dockerfile").read_text().split("\nCMD [", 1)[1]
    assert '"--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"' in cmd
    assert '"--host", "127.0.0.1"' in cmd


async def test_proxy_headers_take_the_client_from_caddy_but_not_from_anyone_else() -> None:
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    seen: list[Any] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["client"])

    mw = ProxyHeadersMiddleware(inner, trusted_hosts="127.0.0.1")  # the CMD's setting
    for kind in ("http", "websocket"):
        for peer in ("127.0.0.1", "198.51.100.4"):
            scope = {
                "type": kind,
                "scheme": "http" if kind == "http" else "ws",
                "client": (peer, 40000),
                "headers": [(b"x-forwarded-for", b"203.0.113.9")],
            }
            await mw(scope, None, None)  # type: ignore[arg-type]
    hosts = [c[0] for c in seen]
    assert hosts == ["203.0.113.9", "198.51.100.4", "203.0.113.9", "198.51.100.4"]


def test_image_sets_its_own_code_modes_and_checks_the_import_as_the_app_user() -> None:
    """BUGS #19: a clone made under umask 077 left the code unreadable to the app user."""
    text = (DEPLOY / "Dockerfile").read_text()
    final = text.split("\nFROM python:3.12-slim\n", 1)[1]
    copy = final.index("COPY app ./app")
    chmod = final.index("RUN chmod -R u=rwX,go=rX /app/app")
    user = final.index("USER app")
    check = final.index('RUN ENV=development python -c "import app.main"')
    assert copy < chmod < user < check < final.index("CMD [")


def test_caddy_does_not_advertise_http3() -> None:
    text = (DEPLOY / "Caddyfile").read_text()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    assert "{\n\tservers {\n\t\tprotocols h1 h2\n\t}\n}\n\n{$DOMAIN} {" in code
    assert "reverse_proxy localhost:8000" in code
