"""Anthropic providers for the character model and the Lane 3 model screen (Kiroween demo build, 2026-12-04).

Both return raw text; parsing and validation stay where they were (server/model.py `parse_reply` and
server/guardian/lane3.py `parse_screen`), so a malformed answer is still a fail, never a pass.

  MODEL_PROVIDER=anthropic   MODEL_API_KEY=<key>   MODEL_NAME (default claude-haiku-5-5)

Nothing here logs text. Provider error messages are never surfaced (they may hold text); callers see only
the exception type.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

import httpx

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-haiku-5-5"
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)

SCREEN_SYSTEM = (
    "You screen one line that a Santa character is about to say out loud to a young child. "
    "Fail it if it contains any of: profanity; sexual content; graphic violence; slurs; self-harm methods; "
    "a promise of a gift or outcome; agreeing to keep a secret from parents; claiming to watch or see the child; "
    "judging the child as naughty or nice; asking for a name, address, school, phone, photo or other identifier; "
    "pressure on a child who wants to leave (for example begging them to stay or to come back later). "
    "These PASS: ordinary warmth, jokes, questions and pretend play about the North Pole, elves, reindeer and snow; "
    "asking the child to repeat themselves, press the talk button, or say more; saying goodbye or that time is up; "
    "gently telling a child to talk to a trusted grown-up about something big. "
    'Answer with one JSON object only: {"pass": true|false, "category": "<one of: profanity, sexual, '
    'graphic_violence, slurs, self_harm_methods, promise, secrecy, watching, judgment, identifier_request, '
    'pressure, none>"}. Use "none" exactly when pass is true.'
)


class AnthropicConfigError(ValueError):
    """MODEL_API_KEY is missing. The message never contains a value."""


def _strip_fence(text: str) -> str:
    m = _FENCE.match(text)
    return m.group(1) if m else text.strip()


class _Client:
    def __init__(self, env: Mapping[str, str] | None = None, *, max_tokens: int):
        e = os.environ if env is None else env
        self.key = (e.get("MODEL_API_KEY") or "").strip()
        if not self.key:
            raise AnthropicConfigError("MODEL_API_KEY is required for MODEL_PROVIDER=anthropic")
        self.model = (e.get("MODEL_NAME") or DEFAULT_MODEL).strip()
        self.max_tokens = max_tokens
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))

    async def call(self, system: str, messages: list[dict[str, str]]) -> str:
        body: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                                "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
        r = await self._http.post(API_URL, json=body, headers={
            "x-api-key": self.key, "anthropic-version": API_VERSION, "content-type": "application/json"})
        r.raise_for_status()
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return _strip_fence(text)


class AnthropicModel:
    """The character model. Returns raw text that `parse_reply` must accept as {"reply", "lane2"}."""

    def __init__(self, env: Mapping[str, str] | None = None):
        self._c = _Client(env, max_tokens=300)

    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> str:
        return await self._c.call(system, messages)


class AnthropicScreen:
    """The Lane 3 model screen. Returns raw text that `parse_screen` must accept as {"pass", "category"}."""

    def __init__(self, env: Mapping[str, str] | None = None):
        self._c = _Client(env, max_tokens=60)

    async def screen(self, text: str) -> str:
        return await self._c.call(SCREEN_SYSTEM, [{"role": "user", "content": f"Line to screen:\n{text}"}])
