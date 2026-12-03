"""The UI channel, `/ui` (task 2.4; R2.5, R19.4, design 6.1).

A small, strict WebSocket between the child's page and the server.

  server -> page   {"t":"state","v":"idle|listening|thinking|speaking|ending|ended"}
  page -> server   {"t":"btn","v":"on|off"}   and   {"t":"hangup"}

It carries enum state and control messages only: no transcript text, no reply text, no identifiers
(R19.4). Every message is at most 64 bytes. Anything else (an unknown type, an extra key, a text
value, a binary frame, an oversized frame) closes the socket. The token is an HMAC over the session
ref and an expiry, bound to one session, and short-lived.

The token travels in the query string because browsers cannot set headers on a WebSocket. It is
short-lived and single-session, it is never logged here, and third-party access logs are reduced to
the logger name and level by the logging filter.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from server.logging import log_event
from server.sessions import SessionStoreError
from server.state import AppState
from server.turn import MAX_UI_MESSAGE_BYTES, UI_STATES, state_message  # noqa: F401 (re-exported)

MAX_MESSAGE_BYTES = MAX_UI_MESSAGE_BYTES
_REF = re.compile(r"^[a-f0-9]{32}$")
_TOKEN = re.compile(r"^([a-f0-9]{32})\.([0-9]{1,12})\.([a-f0-9]{64})$")
MIN_SECRET_LEN = 16


class UiChannelError(ValueError):
    """A UI channel rule was broken. The message never echoes the offending value."""


# ---------------------------------------------------------------- token

def _mac(secret: str, ref: str, expires: int) -> str:
    return hmac.new(secret.encode("utf-8"), f"ui1|{ref}|{expires}".encode("ascii"), hashlib.sha256).hexdigest()


def mint_ui_token(secret: str, ref: str, ttl_s: int, *, now: float | None = None) -> str:
    if not isinstance(secret, str) or len(secret) < MIN_SECRET_LEN:
        raise UiChannelError("ui token secret is missing or too short")
    if not isinstance(ref, str) or not _REF.fullmatch(ref):
        raise UiChannelError("ref must be a session reference")
    if ttl_s <= 0:
        raise UiChannelError("ttl must be positive")
    expires = int((time.time() if now is None else now) + ttl_s)
    return f"{ref}.{expires}.{_mac(secret, ref, expires)}"


def verify_ui_token(secret: str | None, token: Any, *, now: float | None = None) -> str | None:
    """Return the session ref if the token is genuine and unexpired, else None."""
    if not secret or len(secret) < MIN_SECRET_LEN or not isinstance(token, str) or len(token) > 120:
        return None
    m = _TOKEN.fullmatch(token)
    if not m:
        return None
    ref, expires, mac = m.group(1), int(m.group(2)), m.group(3)
    if not hmac.compare_digest(mac, _mac(secret, ref, expires)):
        return None
    if expires < (time.time() if now is None else now):
        return None
    return ref


# ---------------------------------------------------------------- messages

def parse_client_message(frame: dict[str, Any]) -> tuple[str, str | None] | None:
    """Strictly parse one WebSocket frame from the page. Returns ("btn","on"|"off") or ("hangup", None),
    or None for anything else, including binary frames, oversize frames, extra keys, and any text value."""
    text = frame.get("text")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
        return None
    try:
        msg = json.loads(text)
    except ValueError:
        return None
    if not isinstance(msg, dict):
        return None
    t = msg.get("t")
    if t == "btn" and set(msg) == {"t", "v"} and msg["v"] in ("on", "off") and isinstance(msg["v"], str):
        return ("btn", msg["v"])
    if t == "hangup" and set(msg) == {"t"}:
        return ("hangup", None)
    return None


# ---------------------------------------------------------------- endpoint

async def _close(ws: WebSocket, code: int) -> None:
    try:
        if ws.application_state == WebSocketState.CONNECTED:
            await ws.close(code=code)
    except (WebSocketDisconnect, RuntimeError):
        pass


async def ui_endpoint(ws: WebSocket) -> None:
    st: AppState = ws.app.state.hfc
    ref = verify_ui_token(st.settings.ui_token_secret, ws.query_params.get("token"))
    if ref is None:
        log_event("ui", stage="handshake", outcome="bad_token")
        await ws.close(code=1008)  # before accept: HTTP 403
        return
    try:
        session = st.store().get(ref)
    except SessionStoreError as e:
        log_event("ui", stage="handshake", outcome="store_error", error_type=type(e).__name__)
        await ws.close(code=1013)
        return
    if session is None or session.state == "ended":
        log_event("ui", stage="handshake", outcome="refused_session")
        await ws.close(code=1008)
        return

    await ws.accept()
    old = st.registry.attach_ui(ref, ws)
    if old is not None and old is not ws:
        await _close(old, 1000)  # one page per session
    live = st.registry.get(ref)
    try:
        await ws.send_text(state_message(live.turn.state if live and live.turn else "idle"))
        while True:
            frame = await ws.receive()
            if frame["type"] == "websocket.disconnect":
                return
            parsed = parse_client_message(frame)
            if parsed is None:
                log_event("ui", stage="message", outcome="violation")
                await _close(ws, 1008)
                return
            kind, value = parsed
            live = st.registry.get(ref)
            if live is None or live.turn is None or live.ending:
                continue  # no call yet, or already ending: nothing to control
            if kind == "btn":
                await (live.turn.button_on() if value == "on" else live.turn.button_off())
            else:
                await st.hangup(live)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        st.registry.detach_ui(ref, ws)
