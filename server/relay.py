"""The ConversationRelay WebSocket, `/relay` (task 2.3; R1.3, R1.5, R1.6, R16.6).

Handshake: the X-Twilio-Signature header is validated before the socket is accepted. Then the
first message must be `setup`:
  initial    `s` and `callSid` must match a `connecting` record, whose `from` is that session's own
             opaque identity. The record becomes `active` in one atomic update.
  reconnect  the record must be `active` with the same `callSid`, this process must still hold the
             live call, and the session must not be ending. Otherwise the call is lost.
Any other first message, or any mismatch, gets the goodbye `play`, a short wait, and `end`.

Defense in depth (author decision 2026-12-02): once a session starts ending, every `prompt` is
ignored. The registry flag is set synchronously when ending begins, and the session record is
checked again on every prompt, so a prompt that arrives late never reaches a handler.

Prompts go to the call's TurnController (task 2.4), which keeps only final prompts that arrive while the
Turn is listening. `run_turn()` (2.9) plugs in through `RelayHandlers`. Message text is never logged.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from server import send_guard
from server.logging import log_event
from server.sessions import SessionStoreError
from server.state import AppState, LiveSession
from server.tokens import IDENTITY_RE
from server.webhooks import valid_signature

_REF = re.compile(r"^[a-f0-9]{32}$")
_CALL_SID = re.compile(r"^CA[a-f0-9]{32}$")
_ERROR_CODE = re.compile(r"code:\s*(\d{5})")
_SESSION_ENDING_CODES = {64104, 64105}  # Twilio: these end the session (design section 1)


class _Gone(Exception):
    """The peer closed the socket."""


async def _recv_json(ws: WebSocket, st: AppState, timeout: float | None = None) -> dict[str, Any] | None:
    """Next JSON object from the peer. None for a frame that is not a JSON object. Raises _Gone on close."""
    try:
        frame = await asyncio.wait_for(ws.receive(), timeout)
    except asyncio.TimeoutError:
        raise _Gone from None
    if frame["type"] == "websocket.disconnect":
        raise _Gone
    text = frame.get("text")
    if text is None or len(text) > st.settings.max_message_bytes:
        return None
    try:
        msg = json.loads(text)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) and isinstance(msg.get("type"), str) else None


async def _send(ws: WebSocket, msg: dict[str, Any]) -> bool:
    """`play` and `end` only, through the send guard (text needs a Lane 3 pass token)."""
    try:
        if ws.application_state != WebSocketState.CONNECTED:
            return False
        await send_guard.send(ws, msg)
        return True
    except (WebSocketDisconnect, RuntimeError):
        return False


async def _close(ws: WebSocket, code: int = 1000) -> None:
    try:
        if ws.application_state == WebSocketState.CONNECTED:
            await ws.close(code=code)
    except (WebSocketDisconnect, RuntimeError):
        pass


async def refuse(ws: WebSocket, st: AppState, reason: str) -> None:
    """Goodbye `play`, a bounded wait so the clip can be heard, then `end` (design 6.9)."""
    log_event("relay", stage="setup", outcome=reason)
    if st.settings.goodbye_url:
        await _send(ws, {"type": "play", "source": st.settings.goodbye_url})
        await asyncio.sleep(max(0.0, st.settings.goodbye_wait_s))
    await _send(ws, {"type": "end"})
    await _close(ws)


def _setup_fields(msg: dict[str, Any]) -> tuple[str, str, str, str] | None:
    params = msg.get("customParameters")
    ref = params.get("s") if isinstance(params, dict) else None
    call_sid, frm = msg.get("callSid"), msg.get("from")
    ctype = msg.get("connectionType", "initial")
    if not (isinstance(ref, str) and _REF.fullmatch(ref) and isinstance(call_sid, str)
            and _CALL_SID.fullmatch(call_sid) and isinstance(frm, str) and ctype in {"initial", "reconnect"}):
        return None
    identity = frm.removeprefix("client:") if frm.startswith("client:") else ""
    if not IDENTITY_RE.fullmatch(identity):
        return None
    return ref, call_sid, identity, ctype


async def _handle_setup(st: AppState, ws: WebSocket, msg: dict[str, Any] | None) -> LiveSession | None:
    fields = _setup_fields(msg) if msg and msg.get("type") == "setup" else None
    if fields is None:
        await refuse(ws, st, "bad_setup")
        return None
    ref, call_sid, identity, ctype = fields
    try:
        store = st.store()
        session = store.get(ref)
        if session is None or session.identity != identity:
            await refuse(ws, st, "refused_session")
            return None
        if ctype == "initial":
            # The record must be 'connecting' for this exact call. mark_active is the atomic check.
            if session.state != "connecting" or session.call_sid != call_sid or not store.mark_active(ref, call_sid):
                await refuse(ws, st, "refused_session")
                return None
            log_event("relay", stage="setup", outcome="active")
            return st.start_live(ref, call_sid, identity, ws)
        # reconnect: the same call, still held by this process, and not ending.
        live = st.registry.get(ref)
        if (live is None or live.ending or live.call_sid != call_sid or live.identity != identity
                or not store.is_active_call(ref, call_sid)):
            await refuse(ws, st, "reconnect_lost")
            return None
        old = st.registry.attach(live, ws)
        if old is not None and old is not ws:
            await _close(old)  # the new socket takes over; a stale one must not keep talking
        log_event("relay", stage="setup", outcome="reconnected")
        return live
    except SessionStoreError as e:
        log_event("relay", stage="setup", outcome="store_error", error_type=type(e).__name__)
        await refuse(ws, st, "store_error")
        return None


async def _dispatch(st: AppState, live: LiveSession, msg: dict[str, Any]) -> bool:
    """Route one message. Returns False when the socket should be closed."""
    kind = msg["type"]
    h = st.handlers
    if kind == "prompt":
        # Defense in depth: nothing is acted on once the session has started ending.
        if not live.accepts_prompts or st.session_ended(live.ref):
            live.ignored_prompts += 1
            st.registry.mark_ending(live.ref, live.end_cause or "dropped")
            if live.turn is not None:
                live.turn.end_nowait()
            log_event("relay", stage="prompt", outcome="ignored_ending")
            return True
        # Only a final prompt, and only while the Turn is listening, is ever kept (R2.4, R3.2).
        if live.turn is not None:
            await live.turn.prompt(msg.get("voicePrompt"), msg.get("last"))
        return True
    if kind == "interrupt":
        log_event("relay", cr_event="interrupt")
        if h.on_interrupt and live.accepts_prompts:
            await h.on_interrupt(live, msg)
    elif kind == "info":
        if h.on_info and live.accepts_prompts:
            await h.on_info(live, msg)
    elif kind == "dtmf":
        log_event("relay", cr_event="dtmf")  # never acted on: a child's keypad is not an input
        if h.on_dtmf and live.accepts_prompts:
            await h.on_dtmf(live, msg)
    elif kind == "error":
        m = _ERROR_CODE.search(str(msg.get("description", "")))
        code = int(m.group(1)) if m else None
        if code is not None:
            log_event("relay", cr_event="error", twilio_error=code)
        if code in _SESSION_ENDING_CODES:
            st.end_session(live.ref, "error")
            return False
        if h.on_error and live.accepts_prompts:
            await h.on_error(live, msg)
    else:
        log_event("relay", cr_event="unknown")
    return True


async def relay_endpoint(ws: WebSocket) -> None:
    st: AppState = ws.app.state.hfc
    if not st.settings.ready:
        log_event("relay", stage="handshake", outcome="not_configured")
        await ws.close(code=1013)
        return
    signature = ws.headers.get("x-twilio-signature")
    query = ws.url.query
    if query or not any(valid_signature(st.settings, u, {}, signature) for u in st.settings.relay_urls):
        log_event("relay", stage="handshake", outcome="bad_signature")
        await ws.close(code=1008)  # before accept: the client sees HTTP 403
        return
    await ws.accept()
    live: LiveSession | None = None
    try:
        try:
            first = await _recv_json(ws, st, st.settings.setup_timeout_s)
        except _Gone:
            log_event("relay", stage="setup", outcome="no_setup")
            return
        live = await _handle_setup(st, ws, first)
        if live is None:
            return
        junk = 0
        while True:
            msg = await _recv_json(ws, st)
            if msg is None:
                junk += 1
                if junk > st.settings.max_junk_messages:
                    log_event("relay", stage="loop", outcome="too_many_bad_messages")
                    await _close(ws, 1008)
                    return
                continue
            if live.ws is not ws:  # replaced by a reconnect: this socket is stale
                return
            if not await _dispatch(st, live, msg):
                await _close(ws)
                return
    except _Gone:
        pass
    except WebSocketDisconnect:
        pass
    finally:
        if live is not None:
            # A drop is not the end of the call: Twilio may reconnect. The call ends through the
            # connect-action or status callback, or the goodbye path.
            st.registry.detach(live, ws)
