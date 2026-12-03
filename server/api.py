"""The author test path: POST /api/test/session (task 2.12a; R1.8). TEST MODE ONLY.

The route is registered only when HFC_ENABLE_TEST_MINTING is exactly "true". With the production config the
variable is unset (or "false", as in .env.example), the route does not exist, and the request gets 404.

It issues the same restricted session and tokens as the judge path (task 2.12) will: a session record of kind
`author_test`, a UI token bound to that session, and, when Twilio credentials are configured, a Voice token from
`mint_voice_token`, which takes no grant arguments. It cannot issue anything wider.

  Authorization: Bearer <HFC_AUTHOR_TEST_SECRET>   (at least 16 characters, compared in constant time)
  JSON body: {"first_names": [...], "real_mode": "keep_magic" | "pretend_friend"}   both optional
  200: {"ref", "identity", "ui_token", "test": true[, "voice_token"]}

First names are kept in memory for the session only (they are child data); they never go to the session store,
a log, or a client. Logs say `path=author_test`.
"""
from __future__ import annotations

import hmac
import json
import os
import re

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from server.guardian.lane3 import REAL_MODES
from server.logging import log_event
from server.sessions import SessionStoreError
from server.state import AppState
from server.tokens import TokenError, mint_voice_token
from server.ui_channel import mint_ui_token

FLAG = "HFC_ENABLE_TEST_MINTING"
MIN_SECRET = 16
MAX_BODY = 1024
MAX_NAMES = 4
_NAME = re.compile(r"^[A-Za-z][A-Za-z'\-]{0,29}$")


def test_minting_enabled(env=None) -> bool:
    return (env if env is not None else os.environ).get(FLAG, "") == "true"


def _parse(body: bytes) -> tuple[tuple[str, ...], str] | None:
    try:
        data = json.loads(body.decode("utf-8")) if body else {}
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or set(data) - {"first_names", "real_mode"}:
        return None
    names = data.get("first_names", [])
    mode = data.get("real_mode", "keep_magic")
    if not isinstance(names, list) or len(names) > MAX_NAMES or not all(isinstance(n, str) and _NAME.match(n) for n in names):
        return None
    if mode not in REAL_MODES:
        return None
    return tuple(names), mode


async def test_session(request: Request) -> Response:
    st: AppState = request.app.state.hfc
    secret = st.settings.author_test_secret
    if not secret or len(secret) < MIN_SECRET or not st.settings.ui_ready:
        log_event("session_issue", path="author_test", outcome="not_configured")
        return Response(status_code=503)
    given = request.headers.get("authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {secret}".encode()):
        log_event("session_issue", path="author_test", outcome="refused")
        return Response(status_code=403)
    body = await request.body()
    parsed = _parse(body) if len(body) <= MAX_BODY else None
    if parsed is None:
        log_event("session_issue", path="author_test", outcome="bad_request")
        return Response(status_code=400)
    names, mode = parsed
    try:
        s = st.store().issue("author_test", ttl_s=st.settings.session_issue_ttl_s)
    except SessionStoreError as e:
        log_event("session_issue", path="author_test", outcome="store_error", error_type=type(e).__name__)
        return Response(status_code=503)
    st.set_session_options(s.ref, first_names=names, real_mode=mode)
    out = {"ref": s.ref, "identity": s.identity, "test": True,
           "ui_token": mint_ui_token(st.settings.ui_token_secret, s.ref, st.settings.ui_token_ttl_s)}
    try:
        out["voice_token"] = mint_voice_token(s.identity)
    except TokenError:
        pass  # no Twilio credentials (mock and eval runs): the session still works on the mock relay
    log_event("session_issue", path="author_test", outcome="issued", label="MOCK" if "voice_token" not in out else "LIVE")
    return JSONResponse(out)


def routes(env=None) -> list[Route]:
    """The test route, only when the flag is set. Otherwise no route, so the path is a 404."""
    return [Route("/api/test/session", test_session, methods=["POST"])] if test_minting_enabled(env) else []
