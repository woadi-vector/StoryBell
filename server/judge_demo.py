"""Judge access for the Kiroween demo: POST /api/kiroween/session (2026-12-04; a narrow stand-in for task 2.12).

The page sends {"code": "<access code>"}. The code lives only in the HFC_KIROWEEN_CODE environment variable and
in the private judges' field of the Devpost form, never in the repo or the page. A right code issues the same
restricted session as the author test path: a `judge_kiroween` session, a UI token bound to it, and a Voice token
from `mint_voice_token` (outgoing to our TwiML App only).

Limits come from config/judges.toml [kiroween]: `sessions_per_hour` across all judges, `access_until` as the
cutoff, and `session_minutes` per call (enforced in AppState.start_live). Five wrong codes from one client in
`pin_lockout_minutes` lock that client out. Counters are in memory: a restart resets them, which is acceptable
for a judging demo and is noted as pending work (task 2.10, the full limiter).

Logs carry enums only. The code is compared in constant time and never logged.
"""
from __future__ import annotations

import hmac
import json
import os
import time
from collections import deque
from datetime import datetime, timezone

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from server import config as cfg
from server.logging import log_event
from server.sessions import SessionStoreError
from server.state import AppState
from server.tokens import TokenError, mint_voice_token
from server.ui_channel import mint_ui_token

ENV = "HFC_KIROWEEN_CODE"
MIN_CODE = 6
MAX_BODY = 256

_issued: deque[float] = deque()
_failures: dict[str, deque[float]] = {}


def _limits() -> dict:
    return cfg.load().judges["kiroween"]


def _client(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown"))[:64]


def reset_counters() -> None:
    _issued.clear()
    _failures.clear()


async def kiroween_session(request: Request) -> Response:
    st: AppState = request.app.state.hfc
    code = os.environ.get(ENV, "")
    if len(code) < MIN_CODE or not st.settings.ui_ready:
        log_event("session_issue", path="judge_kiroween", outcome="not_configured")
        return Response(status_code=503)
    lim, now = _limits(), time.time()
    if datetime.now(timezone.utc) > lim["access_until"]:
        log_event("session_issue", path="judge_kiroween", outcome="closed")
        return JSONResponse({"error": "closed"}, status_code=403)

    who = _client(request)
    fails = _failures.setdefault(who, deque())
    window = lim["pin_lockout_minutes"] * 60
    while fails and now - fails[0] > window:
        fails.popleft()
    if len(fails) >= lim["pin_max_failures"]:
        log_event("session_issue", path="judge_kiroween", outcome="locked")
        return JSONResponse({"error": "locked"}, status_code=429)

    body = await request.body()
    try:
        given = json.loads(body.decode("utf-8")).get("code", "") if 0 < len(body) <= MAX_BODY else ""
    except (ValueError, UnicodeDecodeError, AttributeError):
        given = ""
    if not isinstance(given, str) or not hmac.compare_digest(given.strip().encode(), code.encode()):
        fails.append(now)
        log_event("session_issue", path="judge_kiroween", outcome="refused")
        return JSONResponse({"error": "code"}, status_code=403)

    while _issued and now - _issued[0] > 3600:
        _issued.popleft()
    if len(_issued) >= lim["sessions_per_hour"]:
        log_event("session_issue", path="judge_kiroween", outcome="rate_limited")
        return JSONResponse({"error": "busy"}, status_code=429)

    try:
        s = st.store().issue("judge_kiroween", ttl_s=st.settings.session_issue_ttl_s)
        voice_token = mint_voice_token(s.identity)
    except TokenError as e:
        # The message names missing variables only, never a value (server/tokens.py).
        log_event("session_issue", path="judge_kiroween", outcome="token_error", error_type=type(e).__name__)
        print(f"judge_kiroween: {e}", flush=True)
        return Response(status_code=503)
    except SessionStoreError as e:
        log_event("session_issue", path="judge_kiroween", outcome="error", error_type=type(e).__name__)
        return Response(status_code=503)
    _issued.append(now)
    st.set_session_options(s.ref, first_names=(), real_mode=st.settings.real_mode)
    log_event("session_issue", path="judge_kiroween", outcome="issued")
    return JSONResponse({"ref": s.ref, "voice_token": voice_token, "minutes": lim["session_minutes"],
                         "ui_token": mint_ui_token(st.settings.ui_token_secret, s.ref, st.settings.ui_token_ttl_s)})


routes = [Route("/api/kiroween/session", kiroween_session, methods=["POST"])]
