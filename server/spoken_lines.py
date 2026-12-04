"""Santa's fixed lines spoken through ConversationRelay TTS instead of pre-recorded clips (2026-12-04).

Why: the character voice is an ElevenLabs library voice. Twilio speaks it on Twilio's account, but synthesizing
clip files with ElevenLabs' own API needs a paid ElevenLabs plan (HTTP 402). With HFC_SPOKEN_LINES=true, each
line in characters/santa/clips.yaml is screened once at startup by Lane 3 (local checks and the model screen),
exactly like a live reply, and the resulting `Screened` tokens are sent with `send_guard.send_screened`. A line
that fails the screen is dropped and logged as an enum; its kind falls back to any clip file that exists.

Nothing unscreened can be spoken: the send guard still verifies every token. The 150 ms silence clip stays a
file (silence has no text).
"""
from __future__ import annotations

from pathlib import Path

import yaml

from server.guardian.lane3 import Lane3, ReplyContext, Screened
from server.logging import log_event

ROOT = Path(__file__).resolve().parents[1]
LINES_FILE = ROOT / "characters" / "santa" / "clips.yaml"


def load_lines(path: Path = LINES_FILE) -> dict[str, list[str]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {k: [str(x) for x in v] for k, v in data.items() if isinstance(v, list)}


async def prepare(lane3: Lane3, lines: dict[str, list[str]] | None = None) -> dict[str, list[Screened]]:
    out: dict[str, list[Screened]] = {}
    passed = failed = 0
    for kind, texts in (lines or load_lines()).items():
        for text in texts:
            v = await lane3.screen(text, ReplyContext())
            if v.passed and v.screened is not None:
                out.setdefault(kind, []).append(v.screened)
                passed += 1
            else:
                failed += 1
                log_event("spoken_lines", stage=kind, outcome="screen_failed", cause=v.category)
    log_event("spoken_lines", stage="prepare", outcome="done", count=passed, failed=failed)
    return out


FALLBACK = {"ask_again": ("recovery",), "lane1_redirect_general": ("safe",), "lane1_redirect_harm": ()}


def pick(spoken: dict[str, list[Screened]], kind: str, index: int) -> Screened | None:
    """The line for rotation index `index` (1-based, from server/clips.py), wrapping if a line was dropped.

    If every line of a kind failed the screen, a screened sibling is used: any goodbye for a goodbye, a recovery
    line for ask-again, a safe line for the general redirect. The harm redirect has no substitute by design."""
    lines = spoken.get(kind) or []
    if not lines:
        siblings = (tuple(k for k in spoken if k.startswith("goodbye_")) if kind.startswith("goodbye_")
                    else FALLBACK.get(kind, ()))
        for k in siblings:
            if spoken.get(k):
                lines = spoken[k]
                break
    return lines[(index - 1) % len(lines)] if lines else None
