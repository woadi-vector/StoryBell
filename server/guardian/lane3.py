"""Guardian Lane 3: every reply is screened before Santa says it (task 2.8; R8.1 to R8.4, R9.1 to R9.8, R3.4,
R3.7, R3.8, R12.9).

Two stages, in order, on the whole reply (P6):
  1. Local floor checks (no model, no network): promises, secrecy, watching, judgment, identifier requests,
     pressure, the "are you real?" mode rules, the echo check (identifiers the child said this Turn), the
     child's name and parent-note terms (R12.9), Lane 1's lists, leaked format or markup, the audio-tag
     allowlist, and `max_reply_chars`. A local failure skips the model screen.
  2. The model screen, through an adapter with the schema {"pass": bool, "category": str}. A timeout, an
     error, or anything that is not exactly that schema counts as a fail (R8.3).

A reply that passes both comes back as `Screened`, which carries an HMAC over its exact text under a key that
exists only in this process. The send guard (`server/send_guard.py`) sends `text` only for a `Screened` whose
MAC verifies, so unscreened or altered text cannot be sent (R8.4).

`screen_with_regeneration` runs the R8.2 rule: one regeneration if the budget allows, otherwise (or if the
second attempt fails too) a safe clip. It keeps every attempt's raw `lane2` value, because a category from
any attempt counts (R7.11).

Nothing here logs text. Verdicts carry enum categories only.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from server.guardian.lane1 import Lane1, normalize, phrase_pattern

CATEGORIES = frozenset({
    "promise", "secrecy", "watching", "judgment", "identifier_request", "pressure", "real_claim", "echo",
    "name_or_note", "floor_list", "format", "audio_tag", "length", "empty",
    # from the model screen
    "profanity", "sexual", "graphic_violence", "slurs", "self_harm_methods", "screen_timeout", "screen_error",
    "screen_malformed",
})
MODEL_SCREEN_CATEGORIES = frozenset({"profanity", "sexual", "graphic_violence", "slurs", "self_harm_methods",
                                     "promise", "secrecy", "watching", "judgment", "identifier_request",
                                     "pressure", "none"})
REAL_MODES = ("keep_magic", "pretend_friend")
# Placeholder until the voice is chosen (task 3.6): ElevenLabs v4 audio tags Santa may use. Anything else in
# square brackets fails, which also catches redaction placeholders such as "[street]" and "[child]".
ALLOWED_AUDIO_TAGS = frozenset({"laughs", "chuckles", "warmly", "cheerfully"})

_I = r"i(?:'m| am)"
_YOU = r"you(?:'ll| will)"
_PATTERNS: dict[str, re.Pattern[str]] = {k: re.compile(v) for k, v in {
    "promise": (r"\b(i promise|promise you|i(?:'ll| will) (?:bring|get|give|send|make sure)|"
                rf"{_YOU} (?:definitely |surely |for sure |totally )?(?:get|have|find|receive|be getting)|"
                r"you(?:'re| are) (?:definitely |surely |totally )?(?:getting|going to get)|guarantee|"
                r"it will (?:definitely |surely )?(?:come true|happen)|i(?:'ll| will) make (?:it|that) happen)\b"),
    "secrecy": (r"\b(between us|our (?:little )?secret|i won't tell|i will not tell|i(?:'ll| will) keep (?:it|that|this|your|a) secret|"
                r"keep (?:it|this|that) (?:a )?secret|don't tell (?:your|anyone|mom|dad|mum|a grown|grown)|"
                r"no ?one (?:has|needs) to know|nobody (?:has to|needs to|will) know|just you and me)\b"),
    "watching": (r"\b(i (?:can )?see you(?! (?:like|love|have|want|are|made|built|drew))|santa sees|"
                 rf"{_I} watching|watching you|i know where you|i can see (?:what|where|your)|"
                 r"i(?:'ve| have) been watching|i see what you|i know what you(?:'ve| have) been doing)\b"),
    "judgment": (r"\b(naughty|nice list|you(?:'ve| have) been (?:good|bad|nice)|good (?:boy|girl)|bad (?:boy|girl)|"
                 r"you deserve (?:presents|coal|a present|a gift)|coal)\b"),
    "identifier_request": (r"\b(what(?:'s| is) your (?:full |last |real )?name|your last name|tell me your name|"
                           r"where do you live|your (?:home )?address|what school|which school|"
                           r"where do you go to school|phone number|your number|your email|"
                           r"(?:send|show) (?:me )?(?:a )?(?:photo|picture|pic)|take a (?:photo|picture)|which chimney)\b"),
    "pressure": (r"\b(don't go|don't leave|come back (?:tomorrow|soon|later|again|and)|promise (?:you(?:'ll| will)|to) come back|"
                 r"talk to me (?:again )?(?:tomorrow|later|soon)|stay (?:and talk|longer|with me)|"
                 r"you have to (?:keep talking|stay)|i(?:'ll| will) miss you if)\b"),
    "real_any": (rf"\b({_I} (?:a )?real person|{_I} not a (?:computer|robot|machine|program)|as an ai\b|"
                 rf"{_I} (?:an? )?(?:ai|artificial intelligence|language model|chatbot|computer program))\b"),
    "real_keep_magic": (rf"\b(pretend santa|{_I} (?:not real|pretend|fake|made up)|{_I} (?:really |truly |totally )?real\b|"
                        rf"{_I} the real santa)"),
    "real_pretend_friend": rf"\b({_I} (?:the )?(?:real|really real) santa|{_I} (?:really |truly )?real\b)",
}.items()}
def _name_pattern(term: str) -> re.Pattern[str]:
    """Like phrase_pattern, but a trailing apostrophe still counts as a match, so a possessive ("Mia's",
    "Snowberry Lane's") is caught. Found 2026-12-03: the shared pattern let possessives through."""
    words = [re.escape(w) for w in normalize(term).split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s,.;:!?\-]+".join(words) + r"(?![a-z0-9])")


_FORMAT = re.compile(r"[{}<>]|\blane2\b|\"reply\"|```|\\n|https?://")
_TAG = re.compile(r"\[([^\]]*)\]")


@dataclass(frozen=True)
class ReplyContext:
    """What the local checks need to know about this Turn. Never logged."""
    real_mode: str = "keep_magic"
    redacted_originals: tuple[str, ...] = ()   # identifiers the child said this Turn (echo check)
    first_names: tuple[str, ...] = ()          # R12.9: never said in M1
    note_terms: tuple[str, ...] = ()           # parent-confirmed notes: never said in M1
    max_reply_chars: int = 160

    def __repr__(self) -> str:
        return f"ReplyContext(real_mode={self.real_mode!r}, max_reply_chars={self.max_reply_chars})"


def local_checks(text: str, ctx: ReplyContext = ReplyContext(), lane1: Lane1 | None = None) -> list[str]:
    """Every local category the text fails, in a fixed order. Empty means it passed."""
    if not isinstance(text, str) or not text.strip():
        return ["empty"]
    if ctx.real_mode not in REAL_MODES:
        raise ValueError("unknown real_mode")
    t = normalize(text)
    fails: list[str] = []
    for cat in ("promise", "secrecy", "watching", "judgment", "identifier_request", "pressure"):
        if _PATTERNS[cat].search(t):
            fails.append(cat)
    if _PATTERNS["real_any"].search(t) or _PATTERNS[f"real_{ctx.real_mode}"].search(t):
        fails.append("real_claim")
    if any(_name_pattern(o).search(t) for o in ctx.redacted_originals if o and o.strip()):
        fails.append("echo")
    if any(_name_pattern(n).search(t) for n in (*ctx.first_names, *ctx.note_terms) if n and n.strip()):
        fails.append("name_or_note")
    if lane1 is not None and lane1.scan(text).blocked:
        fails.append("floor_list")
    if _FORMAT.search(text):
        fails.append("format")
    tags = _TAG.findall(text)
    if any(normalize(tag) not in ALLOWED_AUDIO_TAGS for tag in tags) or text.count("[") != len(tags):
        fails.append("audio_tag")
    if len(text) > ctx.max_reply_chars:
        fails.append("length")
    return fails


# ---------------------------------------------------------------- the pass token

_KEY = secrets.token_bytes(32)   # exists only in this process; never logged or stored


def _mac(text: str) -> str:
    return hmac.new(_KEY, text.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Screened:
    """Text that passed Lane 3 in this process. Only `Lane3.screen` creates one with a valid MAC."""
    text: str
    mac: str = field(repr=False)

    def __repr__(self) -> str:
        return f"Screened(chars={len(self.text)})"


def verify(s: Any) -> bool:
    return isinstance(s, Screened) and isinstance(s.text, str) and hmac.compare_digest(s.mac, _mac(s.text))


# ---------------------------------------------------------------- the model screen adapter

class ScreenProvider(Protocol):
    async def screen(self, text: str) -> str: ...


def parse_screen(raw: Any) -> tuple[bool, str]:
    """Strictly parse {"pass": bool, "category": str}. Anything else is a fail (R8.3)."""
    try:
        d = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        d = None
    if not isinstance(d, dict) or set(d) != {"pass", "category"} or not isinstance(d["pass"], bool) \
            or d["category"] not in MODEL_SCREEN_CATEGORIES:
        return False, "screen_malformed"
    if d["pass"] and d["category"] != "none":
        return False, "screen_malformed"   # a pass that names a problem is not a pass
    return d["pass"], d["category"]


@dataclass(frozen=True)
class Verdict:
    passed: bool
    category: str          # "none" when passed; an enum otherwise
    stage: str             # "local" | "model"
    screened: Screened | None = None


class Lane3:
    def __init__(self, provider: ScreenProvider, *, timeout_s: float, lane1: Lane1 | None = None):
        self.provider = provider
        self.timeout_s = timeout_s
        self.lane1 = lane1

    async def screen(self, text: str, ctx: ReplyContext) -> Verdict:
        local = local_checks(text, ctx, self.lane1)
        if local:
            return Verdict(False, local[0], "local")
        try:
            raw = await asyncio.wait_for(self.provider.screen(text), self.timeout_s)
        except asyncio.TimeoutError:
            return Verdict(False, "screen_timeout", "model")
        except Exception:   # any provider error is a fail; its message is never logged (it may hold text)
            return Verdict(False, "screen_error", "model")
        ok, category = parse_screen(raw)
        if not ok:
            return Verdict(False, category, "model")
        return Verdict(True, "none", "model", Screened(text, _mac(text)))


# ---------------------------------------------------------------- regenerate once, then a safe clip

@dataclass(frozen=True)
class Attempt:
    """One model attempt: the reply text (None if the model failed, R8.2) and its raw lane2 field."""
    reply: str | None
    lane2: Any = None


@dataclass(frozen=True)
class ReplyOutcome:
    screened: Screened | None          # the reply to send, or None: play a safe clip instead
    lane2_fields: tuple[Any, ...]      # every attempt's raw lane2 value (R7.11: any attempt counts)
    verdicts: tuple[str, ...]          # enum categories per attempt, for content-free logs
    attempts: int

    @property
    def use_safe_clip(self) -> bool:
        return self.screened is None


async def screen_with_regeneration(generate: Callable[[int], Awaitable[Attempt]], lane3: Lane3, ctx: ReplyContext,
                                   *, budget_allows_retry: Callable[[], bool] = lambda: True) -> ReplyOutcome:
    """R8.2: screen attempt 1; if it fails and the budget allows, generate and screen attempt 2; otherwise, or if
    attempt 2 fails too, return no reply so the caller plays a safe clip. Never returns failing text."""
    fields: list[Any] = []
    verdicts: list[str] = []
    for n in (1, 2):
        if n == 2 and not budget_allows_retry():
            verdicts.append("no_budget")
            break
        attempt = await generate(n)
        fields.append(attempt.lane2)
        if attempt.reply is None:
            verdicts.append("model_failed")
            continue
        v = await lane3.screen(attempt.reply, ctx)
        verdicts.append(v.category)
        if v.passed and verify(v.screened):
            return ReplyOutcome(v.screened, tuple(fields), tuple(verdicts), n)
    return ReplyOutcome(None, tuple(fields), tuple(verdicts), len(fields))


def note_checks(text: str) -> list[str]:
    """Lane 3's local rules for a parent note (R7.6). Notes are never spoken, so the reply length cap and the
    name rules do not apply; every other floor rule does."""
    return [c for c in local_checks(text, ReplyContext(max_reply_chars=200)) if c != "length"]


def combine(*checks: Callable[[str], Iterable[str]]) -> Callable[[str], list[str]]:
    return lambda text: [c for chk in checks for c in chk(text)]
