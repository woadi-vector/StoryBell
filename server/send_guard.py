"""The send guard: the only way anything reaches Twilio on the relay socket (task 2.8; R3.4, R8.4, design 6.7).

  send_screened(ws, screened)  a `text` message, only for a `Screened` from Lane 3 whose MAC verifies
  send_play(ws, source)        a `play` message for an https clip URL
  send_end(ws)                 an `end` message
  send(ws, message)            generic entry point: `play` and `end` pass; `text` and every other type raise

There is no way to send text that has not passed Lane 3 in this process. A grep test fails if any other module
under server/ builds a relay `text` message. Message content is never logged.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from server.guardian.lane3 import Screened, verify

ALLOWED_TYPES = frozenset({"text", "play", "end"})
_CAUSE = re.compile(r"^[a-z][a-z_]{0,31}$")


class UnscreenedText(RuntimeError):
    """Someone tried to send text without a valid Lane 3 pass token."""


class SendPolicyError(RuntimeError):
    """A message type or field that our policy does not allow."""


async def _raw(ws: Any, msg: dict[str, Any]) -> None:
    await ws.send_text(json.dumps(msg, separators=(",", ":")))


async def send_screened(ws: Any, screened: Screened, *, preemptible: bool = True) -> None:
    if not verify(screened):
        raise UnscreenedText("text without a valid Lane 3 pass token")
    await _raw(ws, {"type": "text", "token": screened.text, "last": True, "interruptible": True,
                    "preemptible": preemptible})


async def send_play(ws: Any, source: str, *, preemptible: bool = True) -> None:
    p = urlsplit(source) if isinstance(source, str) else None
    if p is None or p.scheme != "https" or not p.hostname or any(c.isspace() for c in source):
        raise SendPolicyError("play source must be an https URL")
    await _raw(ws, {"type": "play", "source": source, "interruptible": True, "preemptible": preemptible})


async def send_end(ws: Any, handoff: str | None = None) -> None:
    """`end`, optionally with `handoffData` that carries only an enum end cause: {"cause": "<enum>"}."""
    msg: dict[str, Any] = {"type": "end"}
    if handoff is not None:
        try:
            data = json.loads(handoff)
        except (TypeError, ValueError):
            raise SendPolicyError("handoffData must be JSON") from None
        if not (isinstance(data, dict) and set(data) == {"cause"} and isinstance(data["cause"], str)
                and _CAUSE.fullmatch(data["cause"])):
            raise SendPolicyError("handoffData may carry only an enum end cause")
        msg["handoffData"] = handoff
    await _raw(ws, msg)


async def send(ws: Any, message: dict[str, Any]) -> None:
    """Generic entry point. Text never goes through here: it needs `send_screened`."""
    kind = message.get("type") if isinstance(message, dict) else None
    if kind == "text":
        raise UnscreenedText("text must go through send_screened with a Lane 3 pass token")
    if kind == "play":
        extra = set(message) - {"type", "source", "preemptible"}
        if extra:
            raise SendPolicyError("unexpected play fields")
        await send_play(ws, message.get("source"), preemptible=message.get("preemptible", True))
        return
    if kind == "end":
        if set(message) - {"type", "handoffData"}:
            raise SendPolicyError("unexpected end fields")
        await send_end(ws, handoff=message.get("handoffData"))
        return
    raise SendPolicyError("message type not allowed")
