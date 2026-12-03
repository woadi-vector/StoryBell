"""Guardian Lane 1: the input floor (task 2.6; R6.1 to R6.9).

List-only in M1 (author decision RV8): a whole-word, case-insensitive scan of the *redacted* Turn
text, adapted from abra/src/agents/guardian.js `seedScan`. No model sees blocked text, for any purpose.

Sources, all additive (R6.3: the floor can only be made stricter):
  seed    rules/lane1_seed.yaml, committed, mild profanity only.
  floor   the private floor file in HFC_GUARDIAN_PRIVATE_DIR (never committed). Its SHA-256 is pinned
          in config/guardian.toml. A file whose hash does not match is refused everywhere. A server
          configured for real calls (live) also refuses to start if the file is missing or the pin is
          unset. Mock and test runs without the file use the seed only.
  parent  an optional parent rules file. It may only add `harm` or `general` entries; any other key
          is refused, so it cannot remove or loosen anything.

Every entry has exactly one category, `harm` or `general` (R6.9). A term listed under both is refused.
`harm` beats `general` when both match, because only `harm` writes the parent note (R6.5).
A masked token such as `f***` is a `general` block (R6.7, defense in depth).

The result carries an enum outcome and a rule id like `floor_harm_3`. It never carries the matched
term, so it is safe to log (`lane1`, `lane1_rule`).
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from server import config as cfg

CATEGORIES = ("harm", "general")
OUTCOMES = ("allow", "block_harm", "block_general")
_MASKED = re.compile(r"(?<![a-z0-9])[a-z]\*{2,}")
_ALLOWED_KEYS = {"harm_review_status", "harm", "general"}
_PARENT_KEYS = {"harm", "general"}


class GuardianConfigError(ValueError):
    """A Guardian list or its pin broke a rule. Messages name the file or rule, never a term."""


def normalize(text: str) -> str:
    """Lowercase, straighten apostrophes, collapse whitespace. Shared by Lanes 1 and 2."""
    t = text.lower().replace("\u2019", "'").replace("\u2018", "'").replace("`", "'")
    return " ".join(t.split())


def phrase_pattern(term: str) -> re.Pattern[str]:
    """Whole-word, whole-phrase match. Inner spaces match any run of whitespace or light punctuation.

    An apostrophe ends a word, so "crap's" and "crap’s" (curly, normalized to a straight apostrophe first)
    still match "crap". Fixed 2026-12-03: the boundary used to treat an apostrophe as part of the word, so a
    floor word, a harm phrase, or a name followed by 's slipped through."""
    words = [re.escape(w) for w in normalize(term).split()]
    if not words:
        raise GuardianConfigError("an entry is empty")
    body = r"[\s,.;:!?\-]+".join(words)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class Lane1Result:
    outcome: str          # allow | block_harm | block_general
    rule_id: str | None   # e.g. "floor_harm_3", "masked"; never the term itself

    @property
    def blocked(self) -> bool:
        return self.outcome != "allow"

    @property
    def category(self) -> str | None:
        return {"block_harm": "harm", "block_general": "general"}.get(self.outcome)


class Lane1:
    def __init__(self, rules: list[Rule], *, floor_loaded: bool, review_status: str):
        self.rules = tuple(rules)
        self.floor_loaded = floor_loaded
        self.review_status = review_status

    def scan(self, redacted_text: str) -> Lane1Result:
        if not isinstance(redacted_text, str) or not redacted_text.strip():
            return Lane1Result("allow", None)
        t = normalize(redacted_text)
        general_hit: str | None = None
        for r in self.rules:
            if r.pattern.search(t):
                if r.category == "harm":
                    return Lane1Result("block_harm", r.rule_id)
                general_hit = general_hit or r.rule_id
        if general_hit:
            return Lane1Result("block_general", general_hit)
        if _MASKED.search(t):
            return Lane1Result("block_general", "masked")
        return Lane1Result("allow", None)

    def counts(self) -> dict[str, int]:
        out = {c: 0 for c in CATEGORIES}
        for r in self.rules:
            out[r.category] += 1
        return out


# ---------------------------------------------------------------- loading

def _read_yaml(path: Path, what: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise GuardianConfigError(f"{what}: not valid YAML") from e
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise GuardianConfigError(f"{what}: must be a mapping")
    return data


def _entries(data: Mapping[str, Any], what: str, *, review_status: str, parent: bool) -> dict[str, list[str]]:
    allowed = _PARENT_KEYS if parent else _ALLOWED_KEYS
    unknown = set(data) - allowed
    if unknown:
        raise GuardianConfigError(f"{what}: unknown keys {sorted(unknown)}; only additions are allowed")
    out: dict[str, list[str]] = {}
    for cat in CATEGORIES:
        items = data.get(cat) or []
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
            raise GuardianConfigError(f"{what}: {cat} must be a list of non-empty strings")
        out[cat] = [normalize(x) for x in items]
    if out["harm"] and not parent:
        if data.get("harm_review_status") != review_status:
            raise GuardianConfigError(f"{what}: the harm list must carry harm_review_status: {review_status} (R6.9)")
    return out


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_lane1(guardian: Mapping[str, Any], *, private_dir: Path | None, live: bool,
               root: Path = cfg.ROOT) -> Lane1:
    """Build Lane 1 from config. Raises GuardianConfigError on any rule break (fail closed)."""
    l1 = guardian.get("lane1", {})
    status = l1.get("harm_review_status", "unreviewed")
    sources: list[tuple[str, dict[str, list[str]]]] = []

    seed_path = root / l1.get("seed_file", "rules/lane1_seed.yaml")
    if not seed_path.is_file():
        raise GuardianConfigError("lane1: the seed file is missing")
    sources.append(("seed", _entries(_read_yaml(seed_path, "lane1 seed"), "lane1 seed", review_status=status, parent=False)))

    pin = (l1.get("private_floor_sha256") or "").strip().lower()
    floor_path = (private_dir / l1.get("private_floor_file", "lane1_floor.yaml")) if private_dir else None
    floor_loaded = False
    if floor_path is not None and floor_path.is_file():
        if not pin:
            if live:
                raise GuardianConfigError("lane1: the private floor hash is not pinned in config")
        elif sha256_file(floor_path) != pin:
            raise GuardianConfigError("lane1: the private floor file does not match its pinned hash")
        else:
            sources.append(("floor", _entries(_read_yaml(floor_path, "lane1 floor"), "lane1 floor",
                                              review_status=status, parent=False)))
            floor_loaded = True
    elif live:
        raise GuardianConfigError("lane1: the private floor file is missing; a live server will not start without it")
    if live and not floor_loaded:
        raise GuardianConfigError("lane1: the private floor is not loaded; a live server will not start without it")

    parent_rel = l1.get("parent_file")
    if parent_rel and (root / parent_rel).is_file():
        sources.append(("parent", _entries(_read_yaml(root / parent_rel, "lane1 parent"), "lane1 parent",
                                           review_status=status, parent=True)))

    seen: dict[str, str] = {}
    rules: list[Rule] = []
    for name, entries in sources:
        for cat in CATEGORIES:
            for i, term in enumerate(entries[cat], 1):
                if seen.get(term, cat) != cat:
                    raise GuardianConfigError(f"lane1 {name}: an entry is listed under both harm and general (R6.9)")
                seen[term] = cat
                rules.append(Rule(f"{name}_{cat}_{i}", cat, phrase_pattern(term)))
    return Lane1(rules, floor_loaded=floor_loaded, review_status=status)
