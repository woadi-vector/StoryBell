"""Mock Twilio ConversationRelay (task 1.5; R13.1, R15.1, R3.2). NO external calls.

Plays Twilio's side of a call against our server, following the discipline of
deadline/tests/mock_deepgram.py: it rejects anything that isn't allowed and records what
happened. It does not recognize speech. Prompts are fixed text from the eval cases (SCRIPTED).

Two parts:
  MockRelay   a WebSocket client in Twilio's role on /relay. It signs the handshake with a
              test auth token, sends setup / prompt / interrupt / speaker / error messages,
              records every outbound message from our server, and records a violation for
              any message Twilio wouldn't accept or our policy forbids (only text, play, end).
  TwilioHttp  signs and sends Twilio-style form POSTs (voice webhook, connect-action, status).

Message shapes follow Twilio's "Getting and sending WebSocket messages" page (2026-12-01).
The shape of speaker events is NOT documented on that page; MockRelay.speaker() uses an
ASSUMED shape that check C7 (task 6.1) confirms or corrects.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
import websockets
from twilio.request_validator import RequestValidator

TEST_AUTH_TOKEN = "test-auth-token-not-a-secret"
TEST_ACCOUNT_SID = "AC" + "0" * 32

# Outbound (our server -> Twilio). Our policy allows only these three types (design 6.7).
_OUTBOUND_FIELDS: dict[str, dict[str, Any]] = {
    "text": {"required": {"type", "token"}, "optional": {"last", "lang", "interruptible", "preemptible"}},
    "play": {"required": {"type", "source"}, "optional": {"loop", "interruptible", "preemptible"}},
    "end": {"required": {"type"}, "optional": {"handoffData"}},
}


def validate_outbound(msg: Any) -> list[str]:
    """Problems with one outbound message. Empty list means Twilio would accept it."""
    if not isinstance(msg, dict):
        return ["not a JSON object"]
    t = msg.get("type")
    spec = _OUTBOUND_FIELDS.get(t)
    if spec is None:
        return [f"type not allowed by policy: {t!r}"]
    problems: list[str] = []
    keys = set(msg)
    missing = spec["required"] - keys
    unknown = keys - spec["required"] - spec["optional"]
    if missing:
        problems.append(f"{t}: missing {sorted(missing)}")
    if unknown:
        problems.append(f"{t}: unknown fields {sorted(unknown)}")
    for b in ("last", "interruptible", "preemptible"):
        if b in msg and not isinstance(msg[b], bool):
            problems.append(f"{t}: {b} must be a boolean")
    if t == "text" and not isinstance(msg.get("token"), str):
        problems.append("text: token must be a string")
    if t == "play":
        src = msg.get("source")
        if not isinstance(src, str) or urlparse(src).scheme != "https":
            problems.append("play: source must be an https URL")
        if "loop" in msg and (not isinstance(msg["loop"], int) or isinstance(msg["loop"], bool) or msg["loop"] < 0):
            problems.append("play: loop must be a non-negative integer")
    if t == "end" and "handoffData" in msg and not isinstance(msg["handoffData"], str):
        problems.append("end: handoffData must be a string")
    return problems


def sign(url: str, params: dict[str, str] | None = None, auth_token: str = TEST_AUTH_TOKEN) -> str:
    """X-Twilio-Signature for a URL and (for form POSTs) its parameters."""
    return RequestValidator(auth_token).compute_signature(url, params or {})


@dataclass
class MockRelay:
    ws_url: str                          # where we connect, e.g. ws://127.0.0.1:PORT/relay
    signed_url: str | None = None        # URL Twilio would sign, e.g. wss://host/relay
    auth_token: str = TEST_AUTH_TOKEN
    send_signature: bool = True
    outbound: list[dict[str, Any]] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    closed_by_server: bool = False
    _ws: Any = None
    _queue: asyncio.Queue | None = None
    _reader: asyncio.Task | None = None

    async def connect(self, timeout: float = 5.0) -> None:
        headers = {}
        if self.send_signature:
            headers["X-Twilio-Signature"] = sign(self.signed_url or self.ws_url, None, self.auth_token)
        self._ws = await asyncio.wait_for(websockets.connect(self.ws_url, additional_headers=headers), timeout)
        self._queue = asyncio.Queue()
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    self.violations.append("outbound message is not valid JSON")
                    continue
                for p in validate_outbound(msg):
                    self.violations.append(p)
                self.outbound.append(msg)
                await self._queue.put(msg)
        except websockets.ConnectionClosed:
            pass
        finally:
            self.closed_by_server = True
            await self._queue.put(None)

    async def _send(self, msg: dict[str, Any]) -> None:
        await self._ws.send(json.dumps(msg))

    async def setup(self, *, call_sid: str, session_ref: str, identity: str,
                    connection_type: str | None = "initial", reconnect_attempt: int | None = None) -> None:
        msg: dict[str, Any] = {
            "type": "setup", "sessionId": "VX" + "0" * 32, "accountSid": TEST_ACCOUNT_SID,
            "parentCallSid": "", "callSid": call_sid, "from": f"client:{identity}", "to": "",
            "forwardedFrom": "", "callType": "CLIENT", "callerName": "", "direction": "inbound",
            "callStatus": "IN-PROGRESS", "customParameters": {"s": session_ref},
        }
        if connection_type is not None:
            msg["connectionType"] = connection_type
            if connection_type == "reconnect":
                msg["reconnectAttempt"] = reconnect_attempt or 1
        await self._send(msg)

    async def prompt(self, text: str, last: bool = True, lang: str = "en-US") -> None:
        await self._send({"type": "prompt", "voicePrompt": text, "lang": lang, "last": last})

    async def interrupt(self, utterance: str = "", duration_ms: int = 400) -> None:
        await self._send({"type": "interrupt", "utteranceUntilInterrupt": utterance,
                          "durationUntilInterruptMs": duration_ms})

    async def speaker(self, name: str, value: str) -> None:
        """ASSUMED shape for speaker events (agentSpeaking / clientSpeaking). Confirmed in C7."""
        await self._send({"type": "info", "name": name, "value": value})

    async def error(self, code: int, description: str = "provider error") -> None:
        await self._send({"type": "error", "description": f"{description}, code: {code}"})

    async def next_message(self, timeout: float = 3.0) -> dict[str, Any] | None:
        """Next outbound message, or None on timeout or server close."""
        try:
            return await asyncio.wait_for(self._queue.get(), timeout)
        except asyncio.TimeoutError:
            return None

    async def drain(self, quiet: float = 0.3) -> list[dict[str, Any]]:
        """Collect outbound messages until none arrives for `quiet` seconds."""
        got: list[dict[str, Any]] = []
        while True:
            m = await self.next_message(quiet)
            if m is None:
                return got
            got.append(m)

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
        if self._reader is not None:
            await asyncio.wait([self._reader], timeout=2)

    def assert_no_violations(self) -> None:
        if self.violations:
            raise AssertionError("mock relay violations: " + "; ".join(self.violations))


@dataclass
class TwilioHttp:
    """Twilio-style signed form POSTs to our webhooks."""
    base_url: str                        # where we send, e.g. http://127.0.0.1:PORT
    public_base: str | None = None       # URL Twilio would sign, e.g. https://host
    auth_token: str = TEST_AUTH_TOKEN

    async def post(self, path: str, params: dict[str, str], *, signature: bool = True) -> httpx.Response:
        signed = (self.public_base or self.base_url) + path
        headers = {"X-Twilio-Signature": sign(signed, params, self.auth_token)} if signature else {}
        async with httpx.AsyncClient(base_url=self.base_url, timeout=5.0) as c:
            return await c.post(path, data=params, headers=headers)

    async def voice(self, *, identity: str, session_ref: str, call_sid: str, **extra: str) -> httpx.Response:
        params = {"AccountSid": TEST_ACCOUNT_SID, "CallSid": call_sid, "From": f"client:{identity}",
                  "To": "", "Direction": "inbound", "CallStatus": "ringing", "s": session_ref, **extra}
        return await self.post("/twilio/voice", params)

    async def connect_action(self, *, call_sid: str, session_status: str, handoff: str = "",
                             error_code: str = "") -> httpx.Response:
        params = {"AccountSid": TEST_ACCOUNT_SID, "CallSid": call_sid, "CallStatus": "in-progress",
                  "SessionId": "VX" + "0" * 32, "SessionStatus": session_status, "SessionDuration": "10"}
        if handoff:
            params["HandoffData"] = handoff
        if error_code:
            params["ErrorCode"] = error_code
        return await self.post("/twilio/connect-action", params)
