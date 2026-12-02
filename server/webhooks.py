"""Signed Twilio webhooks (task 2.3; R1.3, R1.4, R1.6, R16.4, R16.6).

POST /twilio/voice           the TwiML App's voice URL. Checks the signature, then the session
                             record, and marks it used in one atomic update.
POST /twilio/connect-action  the <Connect action> callback after ConversationRelay ends.
POST /twilio/status          call status callbacks.

Every request is validated against the configured public origin, never against the Host header
(a proxy can change it). A bad or missing signature gets an empty 403, and nothing else runs. An
unconfigured server refuses everything (503). Valid-but-unusable requests (unknown, reused,
expired, ended, or mismatched session) get the goodbye TwiML. Logs carry enums only.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from twilio.request_validator import RequestValidator

from server import twiml
from server.logging import log_event
from server.sessions import SessionStoreError
from server.settings import Settings
from server.state import AppState
from server.tokens import IDENTITY_RE

_REF = re.compile(r"^[a-f0-9]{32}$")
_CALL_SID = re.compile(r"^CA[a-f0-9]{32}$")
_STATUS = re.compile(r"^[A-Za-z-]{1,32}$")
_TERMINAL_CALL_STATUSES = {"completed", "failed", "busy", "no-answer", "canceled"}


def xml(body: str) -> Response:
    return Response(body, media_type="text/xml")


def forbidden() -> Response:
    return Response(status_code=403)


def valid_signature(settings: Settings, url: str, params: dict[str, str], signature: str | None) -> bool:
    if not settings.ready or not signature or len(signature) > 200:
        return False
    return RequestValidator(settings.auth_token).validate(url, params, signature)


async def read_form(request: Request, limit: int) -> dict[str, str] | None:
    """Parse a form POST body into single-valued params. None means malformed, oversized, or duplicated."""
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype != "application/x-www-form-urlencoded":
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=bool(body), max_num_fields=100)
    except (ValueError, UnicodeDecodeError):
        return None
    params: dict[str, str] = {}
    for k, v in pairs:
        if k in params:
            return None
        params[k] = v
    return params


async def _checked(request: Request, stage: str) -> tuple[AppState, dict[str, str]] | Response:
    """Common front door: configured, well-formed, and correctly signed. Returns state and params, or a Response."""
    st: AppState = request.app.state.hfc
    if not st.settings.ready:
        log_event("webhook", stage=stage, outcome="not_configured")
        return Response(status_code=503)
    params = await read_form(request, st.settings.max_form_bytes)
    if params is None:
        log_event("webhook", stage=stage, outcome="bad_form")
        return Response(status_code=400)
    url = st.settings.public_origin + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if not valid_signature(st.settings, url, params, request.headers.get("x-twilio-signature")):
        log_event("webhook", stage=stage, outcome="bad_signature")
        return forbidden()
    return st, params


def _goodbye(st: AppState, *, with_clip: bool = True) -> Response:
    url = st.settings.goodbye_url if with_clip else None
    return xml(twiml.goodbye_and_hangup(url))


async def voice(request: Request) -> Response:
    checked = await _checked(request, "voice")
    if isinstance(checked, Response):
        return checked
    st, params = checked

    ref, call_sid, caller = params.get("s", ""), params.get("CallSid", ""), params.get("From", "")
    identity = caller.removeprefix("client:") if caller.startswith("client:") else ""
    if not (_REF.fullmatch(ref) and _CALL_SID.fullmatch(call_sid) and IDENTITY_RE.fullmatch(identity)):
        log_event("webhook", stage="voice", outcome="refused_shape")
        return _goodbye(st)
    try:
        won = st.store().mark_connecting(ref, identity, call_sid)
    except SessionStoreError as e:
        log_event("webhook", stage="voice", outcome="store_error", error_type=type(e).__name__)
        return _goodbye(st)
    if not won:
        # Unknown, reused, expired, ended, or mismatched identity: the store does not say which, on purpose.
        log_event("webhook", stage="voice", outcome="refused_session")
        return _goodbye(st)
    if not (st.settings.greeting and st.settings.voice):
        log_event("webhook", stage="voice", outcome="not_configured")
        st.end_session(ref, "error")
        return _goodbye(st)
    log_event("webhook", stage="voice", outcome="connecting")
    return xml(twiml.connect_relay(ref, app_url=st.settings.public_origin, greeting=st.settings.greeting,
                                   voice=st.settings.voice))


async def connect_action(request: Request) -> Response:
    checked = await _checked(request, "connect_action")
    if isinstance(checked, Response):
        return checked
    st, params = checked

    call_sid = params.get("CallSid", "")
    status = params.get("SessionStatus", "")
    if not _STATUS.fullmatch(status):
        status = "unknown"
    failed = status == "failed"
    try:
        session = st.store().get_by_call_sid(call_sid) if _CALL_SID.fullmatch(call_sid) else None
    except SessionStoreError:
        session = None
    if session is not None:
        cause = "error" if failed else "goodbye" if status in {"ended", "completed"} else "dropped"
        st.end_session(session.ref, cause)
    log_event("webhook", stage="connect_action", outcome=status.lower() if session else "unknown_call")
    # A failed session gets the goodbye clip; an ended one has already said goodbye, so just hang up.
    return _goodbye(st, with_clip=failed or session is None)


async def call_status(request: Request) -> Response:
    checked = await _checked(request, "status")
    if isinstance(checked, Response):
        return checked
    st, params = checked

    call_sid, status = params.get("CallSid", ""), params.get("CallStatus", "").lower()
    if status in _TERMINAL_CALL_STATUSES and _CALL_SID.fullmatch(call_sid):
        try:
            session = st.store().get_by_call_sid(call_sid)
        except SessionStoreError:
            session = None
        if session is not None:
            st.end_session(session.ref, "dropped")
    log_event("webhook", stage="status", outcome=status if _STATUS.fullmatch(status) else "unknown")
    return Response(status_code=204)


routes = [
    Route("/twilio/voice", voice, methods=["POST"]),
    Route("/twilio/connect-action", connect_action, methods=["POST"]),
    Route("/twilio/status", call_status, methods=["POST"]),
]
