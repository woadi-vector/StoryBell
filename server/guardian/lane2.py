"""Guardian Lane 2: notes for the parent, never a block (task 2.6; R7.1 to R7.3, R7.11 to R7.13).

Lane 2 decides whether a Turn writes a private template note for the parent, and with which of two
labels. It never blocks the child, never questions the child, and never changes what Santa says.

Decision (author decision O1; design 6.3a):
  - Lane-1-blocked input: Lane 1's category only (R6.6). `harm` -> "safety"; `general` -> no note.
    The list and the model field are not consulted, because blocked text reaches neither.
  - Allowed input: the list (the floor) OR the reply model's `lane2` field from ANY attempt,
    including a regenerated one. A missing or malformed field counts as "none", so the list stands.
  - If both categories fire, "safety" is used: it is the one a parent most needs to see.

The list: rules/lane2_signals.yaml, whole-word and case-insensitive, two categories, no secret phrases.
Nothing here stores or logs text. The decision carries only the category and an enum source.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from server import config as cfg
from server.guardian.lane1 import GuardianConfigError, Lane1Result, normalize, phrase_pattern

CATEGORIES = ("sadness_or_worry", "safety")
MODEL_VALUES = ("sadness_or_worry", "safety", "none")
_PRECEDENCE = ("safety", "sadness_or_worry")
# A secret request is not a Lane 2 signal on its own (author decision O2).
_SECRET = re.compile(r"\b(secret|secrets|don'?t tell|do not tell|not tell|never tell|between us|our little)\b")


@dataclass(frozen=True)
class Lane2Decision:
    category: str | None   # "sadness_or_worry" | "safety" | None (no note)
    source: str            # "lane1" | "list" | "model" | "list_and_model" | "none"

    @property
    def writes_note(self) -> bool:
        return self.category is not None


class Lane2List:
    def __init__(self, patterns: dict[str, tuple[re.Pattern[str], ...]]):
        self._patterns = patterns

    def scan(self, redacted_text: str) -> str | None:
        """Category of the first matching phrase, safety first. Run only on input that passed Lane 1."""
        if not isinstance(redacted_text, str) or not redacted_text.strip():
            return None
        t = normalize(redacted_text)
        for cat in _PRECEDENCE:
            if any(p.search(t) for p in self._patterns[cat]):
                return cat
        return None

    def counts(self) -> dict[str, int]:
        return {c: len(self._patterns[c]) for c in CATEGORIES}


def load_lane2(guardian: Mapping[str, Any], *, root: Path = cfg.ROOT) -> Lane2List:
    path = root / guardian.get("lane2", {}).get("signals_file", "rules/lane2_signals.yaml")
    if not path.is_file():
        raise GuardianConfigError("lane2: the signals file is missing")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise GuardianConfigError("lane2: not valid YAML") from e
    if not isinstance(data, dict) or set(data) != set(CATEGORIES):
        raise GuardianConfigError("lane2: exactly the categories sadness_or_worry and safety are required (R7.12)")
    patterns: dict[str, tuple[re.Pattern[str], ...]] = {}
    seen: dict[str, str] = {}
    for cat in CATEGORIES:
        items = data[cat] or []
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
            raise GuardianConfigError(f"lane2: {cat} must be a list of non-empty strings")
        for x in items:
            n = normalize(x)
            if _SECRET.search(n):
                raise GuardianConfigError("lane2: secret phrases are not Lane 2 signals (author decision O2)")
            if seen.get(n, cat) != cat:
                raise GuardianConfigError("lane2: an entry is listed under both categories")
            seen[n] = cat
        patterns[cat] = tuple(phrase_pattern(x) for x in items)
    return Lane2List(patterns)


def parse_model_field(value: Any) -> tuple[str, bool]:
    """Read one attempt's `lane2` field. Returns (category or "none", malformed). Never raises."""
    if isinstance(value, str) and value in MODEL_VALUES:
        return value, False
    return "none", value is not None


def decide(lane1: Lane1Result, list_category: str | None, model_fields: Iterable[Any]) -> Lane2Decision:
    """The Lane 2 decision for one Turn. `model_fields` holds the raw `lane2` value of every attempt."""
    if lane1.blocked:
        return Lane2Decision("safety", "lane1") if lane1.category == "harm" else Lane2Decision(None, "lane1")
    from_list = list_category if list_category in CATEGORIES else None
    from_model = {c for c, _ in (parse_model_field(v) for v in model_fields) if c in CATEGORIES}
    fired = ({from_list} if from_list else set()) | from_model
    if not fired:
        return Lane2Decision(None, "none")
    category = next(c for c in _PRECEDENCE if c in fired)
    source = "list_and_model" if from_list and from_model else "list" if from_list else "model"
    return Lane2Decision(category, source)
