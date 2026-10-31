"""AMI-56: `POST /api/client-logs` (the browser's verbose log, stored beside the interview's own
log or in a daily file) and the `[http]` middleware. Fake Supabase; tokens are made at runtime."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import clientlog
from app.interview_log import InterviewLog, interview_log, log_dir
from tests.test_ws_call import client, db, interview_id, token  # noqa: F401  (fixtures)

SID_OTHER = "00000000-0000-4000-8000-000000000099"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clientlog, "limiter", clientlog.RateLimiter())
    clientlog._capped.clear()


def body(**over: Any) -> dict[str, Any]:
    return {
        "page_id": "pg1",
        "route": "/sessions/x/room",
        "lines": [
            {
                "t": "2026-10-31T10:00:00.123Z",
                "ms": 15,
                "area": "ws",
                "level": "info",
                "msg": "open 182ms",
            }
        ],
        **over,
    }


def auth(user: str = "user-1") -> dict[str, str]:
    return {"Authorization": f"Bearer {token(user)}"}


def daily(user: str = "anon") -> Path:
    return log_dir() / "client" / f"{datetime.now(UTC):%Y-%m-%d}_{user}.log"


def client_logs() -> list[Path]:
    return sorted((log_dir() / "interviews").glob("*.client.log"))


# ---- storage ----------------------------------------------------------------------------------


def test_anonymous_lines_go_to_the_daily_anon_file(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/client-logs", json=body(), headers={"User-Agent": "Firefox/159"})
    assert r.status_code == 204 and r.content == b""
    text = daily().read_text()
    assert text.splitlines()[0] == (
        "--- page=pg1 route=/sessions/x/room user=anon ip=testclient ua=Firefox/159 lines=1"
    )
    assert text.splitlines()[1] == "2026-10-31T10:00:00.123Z +15ms INFO  [ws] open 182ms"


def test_an_owned_session_goes_beside_the_interview_log(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
) -> None:
    assert client.post("/api/client-logs", json=body(session_id=interview_id), headers=auth())
    [path] = client_logs()
    assert path.name.endswith(f"_{interview_id}.client.log") and "open 182ms" in path.read_text()
    # The server's log opened later reuses the client log's stem, and the next flush appends.
    server = InterviewLog(interview_id, log_dir())
    assert server.path.name == path.name.replace(".client.log", ".log")
    assert server.client_log_path == path
    server.handler.close()
    client.post(
        "/api/client-logs", json=body(session_id=interview_id, page_id="pg2"), headers=auth()
    )
    assert client_logs() == [path] and path.read_text().count("--- page=") == 2


def test_a_running_interview_log_fixes_the_stem(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
) -> None:
    with interview_log(interview_id) as ilog:
        assert ilog is not None
        client.post("/api/client-logs", json=body(session_id=interview_id), headers=auth())
        assert client_logs() == [ilog.client_log_path]


def test_someone_elses_or_an_unknown_session_goes_to_the_callers_daily_file(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
) -> None:
    for sid in (interview_id, SID_OTHER, "not-a-uuid"):
        assert (
            client.post(
                "/api/client-logs", json=body(session_id=sid), headers=auth("user-2")
            ).status_code
            == 204
        )
    assert client_logs() == [] and daily("user-2").read_text().count("--- page=") == 3
    # anonymous with a session id: the anon file, never the session's
    client.post("/api/client-logs", json=body(session_id=interview_id))
    assert client_logs() == [] and daily().exists()


def test_send_beacon_text_plain_with_the_token_in_the_body(
    client: TestClient,  # noqa: F811
    interview_id: str,  # noqa: F811
) -> None:
    payload = json.dumps(body(session_id=interview_id, token=token()))
    r = client.post(
        "/api/client-logs", content=payload, headers={"Content-Type": "text/plain;charset=UTF-8"}
    )
    assert r.status_code == 204
    [path] = client_logs()
    assert token() not in path.read_text() and "user=user-1" in path.read_text()


def test_a_bad_token_is_anonymous_not_401(
    client: TestClient,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.clog")
    bad = token() + "x"
    r = client.post("/api/client-logs", json=body(), headers={"Authorization": f"Bearer {bad}"})
    assert r.status_code == 204 and "user=anon" in daily().read_text()
    assert any("token rejected" in m.getMessage() for m in caplog.records)
    assert all(bad not in m.getMessage() for m in caplog.records)


# ---- limits -----------------------------------------------------------------------------------


def _lines(n: int, msg: str = "x") -> list[dict[str, Any]]:
    return [{"t": "t", "area": "page", "level": "info", "msg": msg}] * n


def test_line_and_size_limits_are_stricter_for_anonymous_callers(
    client: TestClient,  # noqa: F811
) -> None:
    post = client.post
    assert post("/api/client-logs", json=body(lines=_lines(500)), headers=auth()).status_code == 204
    assert post("/api/client-logs", json=body(lines=_lines(501)), headers=auth()).status_code == 413
    assert post("/api/client-logs", json=body(lines=_lines(100))).status_code == 204
    assert post("/api/client-logs", json=body(lines=_lines(101))).status_code == 413
    big = _lines(60, "y" * 600)  # ~40 KB: fine signed in, too big anonymously
    assert post("/api/client-logs", json=body(lines=big), headers=auth()).status_code == 204
    r = post("/api/client-logs", json=body(lines=big))
    assert r.status_code == 413 and "32 KB" in r.json()["detail"]
    huge = _lines(250, "z" * 600)  # ~150 KB
    assert post("/api/client-logs", json=body(lines=huge), headers=auth()).status_code == 413


@pytest.mark.parametrize(
    "payload, detail",
    [
        ("not json", "not JSON"),
        ("[1]", "must be an object"),
        (json.dumps(body(page_id="bad id!")), "page_id"),
        (json.dumps(body(route="")), "route"),
        (json.dumps(body(lines=[])), "lines"),
    ],
)
def test_malformed_bodies_are_422(
    client: TestClient,  # noqa: F811
    payload: str,
    detail: str,
) -> None:
    r = client.post("/api/client-logs", content=payload)
    assert r.status_code == 422 and detail in r.json()["detail"]


def test_rate_limits_per_user_and_per_anonymous_ip(client: TestClient) -> None:  # noqa: F811
    for _ in range(clientlog.PER_MINUTE):
        assert client.post("/api/client-logs", json=body(), headers=auth()).status_code == 204
    r = client.post("/api/client-logs", json=body(), headers=auth())
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert client.post("/api/client-logs", json=body(), headers=auth("user-2")).status_code == 204
    for _ in range(clientlog.ANON_PER_MINUTE):
        assert client.post("/api/client-logs", json=body()).status_code == 204
    assert client.post("/api/client-logs", json=body()).status_code == 429


def test_the_window_slides() -> None:
    now = [0.0]
    rl = clientlog.RateLimiter(now=lambda: now[0])
    assert all(rl.allow("k", 2) is None for _ in range(2))
    assert rl.allow("k", 2) == 60
    now[0] = 61
    assert rl.allow("k", 2) is None


def test_files_stop_at_5_mb_with_one_marker(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(clientlog, "FILE_CAP", 2000)
    for _ in range(4):
        client.post("/api/client-logs", json=body(lines=_lines(10, "m" * 60)), headers=auth())
    text = daily("user-1").read_text()
    assert len(text.encode()) <= 2000 and text.count(clientlog.CAPPED) == 1
    assert text.endswith(clientlog.CAPPED)
    clientlog._capped.clear()  # a restart: the marker at the end is found again
    client.post("/api/client-logs", json=body(), headers=auth())
    assert daily("user-1").read_text() == text


# ---- sanitising and redaction -----------------------------------------------------------------


def test_lines_are_sanitised_and_secrets_redacted(client: TestClient) -> None:  # noqa: F811
    jwt_like = ".".join(["eyJ" + "hbGciOi", "eyJzdWIi" + "OiJ1In0", "c2lnbmF0dXJl"])
    secret = "sb_" + "secret_" + "abc123"
    msgs = [
        f"Authorization: Bearer {jwt_like}",
        f"socket wss://x/ws?token={jwt_like}&a=1 and {secret}",
        '{"access_token":"' + jwt_like + '","x":1}',
        "password=hunter2 next",
        "bell\x07 esc\x1b[31m del\x7f\ttab",
        "line one\nline two\r\nline three",
        "q" * 2500,
    ]
    lines = [{"t": "t\x00", "area": "WS!", "level": "LOUD", "msg": m} for m in msgs]
    lines.append({"t": "t", "ms": -5, "area": "rtc", "level": "error", "msg": {"o": 1}})
    lines.append("a bare string")
    route = "/room?token=" + jwt_like
    client.post("/api/client-logs", json=body(lines=lines, route=route), headers=auth())
    text = daily("user-1").read_text()
    assert "eyJ" not in text and secret not in text and "hunter2" not in text
    assert "Bearer [redacted]" in text and "token=[redacted]&a=1" in text
    assert '"access_token":"[redacted]"' in text and "password=[redacted] next" in text
    assert "\x07" not in text and "\x1b" not in text and "\x7f" not in text and "\x00" not in text
    assert "bell esc[31m del tab" in text
    assert "line one\n    | line two\n    | line three" in text  # continuation, no forged line
    assert "q" * 2000 + "…[truncated]" in text and "q" * 2001 not in text
    assert "t INFO  [page] Authorization" in text  # bad area and level are coerced
    assert "t ERROR [rtc] {'o': 1}" in text and "+-5ms" not in text
    assert "INFO  [page] a bare string" in text
    assert "route=/room " in text  # no query string in the header
    headers = [ln for ln in text.splitlines() if ln.startswith("---")]
    assert len(headers) == 1


def test_redact_patterns() -> None:
    jwt_like = "eyJ" + "abcdef." + "eyJ" + "ghijk.sig_1"
    assert clientlog.redact(f"x {jwt_like} y") == "x [redacted] y"
    assert clientlog.redact("bearer abc.def") == "Bearer [redacted]"
    assert clientlog.redact("refresh_token=abc") == "refresh_token=[redacted]"
    assert clientlog.redact('"token": "abc"') == '"token": "[redacted]"'
    assert clientlog.redact("plain text, no secrets") == "plain text, no secrets"


# ---- CORS: directly from the frontend origin, and same-origin through the proxy ----------------


def test_a_cross_origin_post_is_allowed_from_cors_origins(client: TestClient) -> None:  # noqa: F811
    pre = client.options(
        "/api/client-logs",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == "http://localhost:5173"
    r = client.post("/api/client-logs", json=body(), headers={"Origin": "http://localhost:5173"})
    assert (
        r.status_code == 204 and r.headers["access-control-allow-origin"] == "http://localhost:5173"
    )
    # The Pages proxy forwards server-to-server: no Origin of ours, just the request.
    proxied = client.post(
        "/api/client-logs", json=body(), headers={"X-Forwarded-For": "203.0.113.9"}
    )
    assert proxied.status_code == 204


# ---- [http] ------------------------------------------------------------------------------------


def _http(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "app.http"]


def test_http_lines_carry_method_path_status_ms_user_ip_and_the_401_reason(
    client: TestClient,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app.http")
    tok = token()
    client.get("/api/questions?tag=x&q=private", headers={"Authorization": f"Bearer {tok}"})
    client.get("/api/questions")
    client.get("/api/questions", headers={"Authorization": f"Bearer {tok}x"})
    client.post(
        "/api/questions",
        json={"question": "", "tags": ["secret-value"]},
        headers={"Authorization": f"Bearer {tok}"},
    )
    client.get("/health")
    client.options(
        "/api/questions",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    lines = [r.getMessage() for r in _http(caplog)]
    assert (
        lines[0].startswith("GET /api/questions?… 200 ")
        and "ms user=user-1 ip=testclient" in lines[0]
    )
    assert (
        lines[1].startswith("GET /api/questions 401 ")
        and 'detail="missing bearer token"' in lines[1]
    )
    assert "user=- " in lines[1]
    assert lines[2].startswith("GET /api/questions 401 ") and 'detail="invalid token: ' in lines[2]
    assert lines[3].startswith("POST /api/questions 422 ")
    assert "validation failed at body.question" in lines[3] and "secret-value" not in lines[3]
    assert lines[4].startswith("GET /health 200 ")
    assert "preflight origin=http://localhost:5173" in lines[5]
    levels = [r.levelno for r in _http(caplog)]
    assert levels[4] == logging.DEBUG and levels[0] == logging.INFO
    assert all(tok not in m and "private" not in m for m in lines)
