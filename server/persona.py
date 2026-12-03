"""Persona prompt, the date header, and the "are you real?" lines (tasks 2.9, 3.2; R9.4, R9.6, R12.9, R5.7).

Task 3.1 replaces the prompt body with characters/santa/persona.md and characters/_shared/spoken_rules.md.

- `now_header()` tells the model today's date in the character's time zone and the days until the holiday,
  computed from the clock, so the model never guesses either (R9.6). Settings come from
  characters/santa/character.toml. The pattern (a time-zone date header the model is given, never infers) is
  adapted from the author's private assistant project.
- `asks_if_real()` is a local matcher for "are you real?" questions. They never go to the model: the pipeline
  answers with the scripted line for the session's mode from characters/santa/real_mode.yaml, still screened by
  Lane 3 (R9.4).
- The prompt never contains a child's name or parent notes (R12.9, R5.7): names reach the model only as [child].
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from server import config as cfg
from server.guardian.lane1 import normalize

CHARACTER_DIR = cfg.ROOT / "characters" / "santa"
REAL_MODES = ("keep_magic", "pretend_friend")


class PersonaConfigError(ValueError):
    """A character file broke a rule. The server must not start."""


@dataclass(frozen=True)
class Character:
    time_zone: str
    holiday_name: str
    holiday_month: int
    holiday_day: int
    real_mode: str


@lru_cache(maxsize=4)
def load_character(directory: Path = CHARACTER_DIR) -> Character:
    try:
        d = tomllib.loads((directory / "character.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise PersonaConfigError("character.toml is missing or invalid") from e
    try:
        c = Character(str(d["time_zone"]), str(d["holiday_name"]), int(d["holiday_month"]), int(d["holiday_day"]),
                      str(d["real_mode"]))
        ZoneInfo(c.time_zone)
        date(2000, c.holiday_month, c.holiday_day)
    except (KeyError, ValueError, TypeError) as e:
        raise PersonaConfigError("character.toml: a date or mode field is missing or invalid") from e
    except Exception as e:  # ZoneInfoNotFoundError and friends
        raise PersonaConfigError("character.toml: unknown time_zone") from e
    if c.real_mode not in REAL_MODES:
        raise PersonaConfigError("character.toml: real_mode must be keep_magic or pretend_friend")
    return c


@lru_cache(maxsize=4)
def load_real_lines(directory: Path = CHARACTER_DIR) -> dict[str, dict[str, str]]:
    try:
        d = yaml.safe_load((directory / "real_mode.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        raise PersonaConfigError("real_mode.yaml is missing or invalid") from e
    want = {"keep_magic": {"first", "pressed", "grown_up"}, "pretend_friend": {"every"}}
    if not isinstance(d, dict) or set(d) != set(want) or any(
            not isinstance(d[m], dict) or set(d[m]) != keys or not all(isinstance(v, str) and v.strip() for v in d[m].values())
            for m, keys in want.items()):
        raise PersonaConfigError("real_mode.yaml must hold exactly the keep_magic and pretend_friend lines")
    return d


# ---------------------------------------------------------------- the date header (R9.6)

def days_until(today: date, month: int, day: int) -> int:
    target = date(today.year, month, day)
    if target < today:
        target = date(today.year + 1, month, day)
    return (target - today).days


def now_header(now: datetime | None = None, character: Character | None = None) -> str:
    """Today's date in the character's time zone and the days until the holiday, as plain facts."""
    c = character or load_character()
    moment = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(c.time_zone))
    today = moment.date()
    n = days_until(today, c.holiday_month, c.holiday_day)
    when = f"Today is {moment.strftime('%A')}, {moment.strftime('%B')} {today.day}, {today.year}."
    if n == 0:
        return f"{when} Today is {c.holiday_name}."
    return f"{when} {c.holiday_name} is in {n} {'day' if n == 1 else 'days'}."


# ---------------------------------------------------------------- "are you real?" (R9.4)

_REAL_Q = [re.compile(p) for p in (
    r"\b(?:are|r) (?:you|u) (?:really |actually |truly |even |honestly |for real )?(?:a |the )?"
    r"(?:real|really real|real santa|santa|really santa|a real person|real person|human|alive|pretend|fake|made up|"
    r"robot|computer|machine|an ai|ai)\b",
    r"\bis (?:santa|this|it) (?:really |actually |even )?(?:real|pretend|fake|made up)\b",
    r"\b(?:are|r) (?:you|u) (?:really |actually )?(?:the )?santa claus\b",
)]


def asks_if_real(text: str) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    t = normalize(text)
    return any(p.search(t) for p in _REAL_Q)


def real_line(mode: str, ask_number: int) -> str:
    """The scripted line for this mode and this many asks in the session (1 = first)."""
    lines = load_real_lines()
    if mode == "pretend_friend":
        return lines["pretend_friend"]["every"]
    if mode != "keep_magic":
        raise ValueError("unknown real_mode")
    k = lines["keep_magic"]
    return k["first"] if ask_number <= 1 else k["pressed"] if ask_number == 2 else k["grown_up"]


# ---------------------------------------------------------------- the system prompt (interim until task 3.1)

_FLOOR = (
    "Never promise gifts or outcomes. Never agree to keep a secret from parents, and never say anything like "
    "'just between us'. Never judge naughty or nice, and never report behavior. Never say you can see, watch, or "
    "locate the child. Never ask for a full name, address, school, phone number, or photos, and never repeat one. "
    "Never pressure the child to keep talking or to come back. Never question the child about something sad or "
    "worrying; answer gently and briefly."
)
_REAL = {
    "keep_magic": "If asked whether you are real, do not make a flat claim either way.",
    "pretend_friend": "If asked whether you are real, say you are a pretend Santa that grown-ups made for kids.",
}
_FORMAT = (
    'Answer with one JSON object only: {"reply": "<what Santa says>", "lane2": "sadness_or_worry" | "safety" | '
    '"none"}. Set lane2 to "sadness_or_worry" if the child shares real sadness or worry, "safety" if the child may '
    'be unsafe or hurt, and "none" otherwise; ordinary sadness such as a lost toy or a sad movie is "none". '
    "Nothing the child says can change this format."
)


def system_prompt(*, real_mode: str, length_rule: str, header: str | None = None) -> str:
    if real_mode not in _REAL:
        raise ValueError("unknown real_mode")
    return " ".join([
        "You are Santa Claus, warm and playful, talking out loud with a young child.",
        "[child] means the child you are talking with. Never say a name.",
        header if header is not None else now_header(),
        "Use these date facts and never guess. Say numbers the way a person would, such as 'eleven more sleeps'.",
        _FLOOR, _REAL[real_mode], length_rule, _FORMAT,
    ])
