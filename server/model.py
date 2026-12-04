"""Provider-neutral model adapter (task 3.3; R3.3, R3.8, R7.11, R8.2, R15.1).

One call per attempt returns Santa's reply and the Lane 2 field together, as JSON:

    {"reply": "<what Santa says>", "lane2": "sadness_or_worry" | "safety" | "none"}

Parsing is strict (R8.2): the output must be one JSON object with a non-empty string `reply` and at most the keys
`reply` and `lane2`. Anything else, including invalid JSON, extra keys, a timeout (`model_ms`), or a provider
error, is a model failure: `Attempt(reply=None)`, which counts as a failed attempt for regenerate-once. A missing
or invalid `lane2` is passed on as is and counts as "none" in the Lane 2 decision (R7.11).

Length (R3.8): the adapter tells the provider the limit (`max_reply_chars`) but never truncates. A sentence cut off
mid-word would sound broken to a child; an over-length reply fails Lane 3 instead, and is regenerated once or
replaced by a safe clip.

Providers: only the mock exists in M1 until the model comparison (task 3.4) picks one. `MODEL_PROVIDER` must be
`mock` (the default); any other value is refused at startup, so no billable path can exist by accident.
Nothing here logs text: outcomes are enums, and provider error messages are never logged (they may hold text).
"""
from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from typing import Any, Protocol

from server.guardian.lane3 import Attempt
from server.logging import log_event
from server.providers.mock_model import MockModel

PROVIDERS = ("mock", "anthropic")   # anthropic chosen by the author 2026-12-04 (Kiroween demo)


class ModelConfigError(ValueError):
    """The configured model provider is not available. The server must not start."""


class ModelProvider(Protocol):
    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> str: ...


def parse_reply(raw: Any) -> Attempt:
    """Strictly parse one model output. Never raises; a bad output is Attempt(reply=None)."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not set(data) <= {"reply", "lane2"}:
        return Attempt(None, None)
    reply = data.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        return Attempt(None, data.get("lane2"))
    return Attempt(reply.strip(), data.get("lane2"))


class ModelAdapter:
    def __init__(self, provider: ModelProvider, *, timeout_s: float, max_reply_chars: int):
        self.provider = provider
        self.timeout_s = timeout_s
        self.max_reply_chars = max_reply_chars

    def length_rule(self) -> str:
        return f"Reply in at most {self.max_reply_chars} characters."

    async def attempt(self, *, system: str, messages: list[dict[str, str]]) -> Attempt:
        try:
            raw = await asyncio.wait_for(self.provider.complete(system=system, messages=messages), self.timeout_s)
        except asyncio.TimeoutError:
            log_event("model", stage="call", outcome="timeout")
            return Attempt(None, None)
        except Exception as e:
            log_event("model", stage="call", outcome="error", error_type=type(e).__name__)
            return Attempt(None, None)
        a = parse_reply(raw)
        log_event("model", stage="call", outcome="ok" if a.reply is not None else "invalid")
        return a


def make_provider(env: Mapping[str, str] | None = None, *, test_model: Any = None) -> ModelProvider:
    """The provider for this process. Test and eval servers pass their scripted mock in."""
    if test_model is not None:
        return test_model
    name = (env if env is not None else os.environ).get("MODEL_PROVIDER", "mock") or "mock"
    if name not in PROVIDERS:
        raise ModelConfigError("MODEL_PROVIDER must be 'mock' or 'anthropic'")
    if name == "anthropic":
        from server.providers.anthropic import AnthropicConfigError, AnthropicModel
        try:
            return AnthropicModel(env)
        except AnthropicConfigError as e:
            raise ModelConfigError(str(e)) from None
    return MockModel()
