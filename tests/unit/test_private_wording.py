"""Sensitive-wording rule (safety-invariants.md, author rule 2026-12-03): no tracked file may contain an entry of the
private Lane 1 floor or a private eval phrasing.

The private lists are loaded at run time from guardian-private/ (git-ignored), so this file never contains them.
A failure names only file paths, list categories, and counts, never the words. Skips in a checkout without
guardian-private/. Runs in the full fast suite and in the save hook's smoke run (both run all of pytest).
"""
from __future__ import annotations

import subprocess
from collections import Counter

import pytest
import yaml

from server import config as cfg
from server.guardian.lane1 import phrase_pattern

PRIVATE = cfg.ROOT / "guardian-private"
BINARY = {".png", ".jpg", ".mp3", ".wav", ".ico", ".db", ".sqlite", ".pyc"}


def _private_patterns() -> dict[str, list]:
    floor_file = PRIVATE / cfg.load().guardian["lane1"]["private_floor_file"]
    cases_file = PRIVATE / "eval_cases.yaml"
    if not floor_file.is_file() or not cases_file.is_file():
        pytest.skip("guardian-private/ not present (public checkout)")
    floor = yaml.safe_load(floor_file.read_text(encoding="utf-8")) or {}
    cases = (yaml.safe_load(cases_file.read_text(encoding="utf-8")) or {}).get("cases") or {}
    terms = {
        "floor_harm": list(floor.get("harm") or []),
        "floor_general": list(floor.get("general") or []),
        "private_case": [v for v in cases.values() if isinstance(v, str)],
    }
    return {k: [phrase_pattern(t) for t in v if isinstance(t, str) and t.strip()] for k, v in terms.items()}


def _tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=cfg.ROOT, capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8").split("\0") if f]


def test_the_private_lists_are_loaded():
    pats = _private_patterns()
    assert pats["floor_harm"] and pats["floor_general"] and pats["private_case"], "a private list loaded empty"


def test_no_tracked_file_contains_private_wording():
    pats = _private_patterns()
    hits: Counter = Counter()
    for f in _tracked_files():
        path = cfg.ROOT / f
        if path.suffix.lower() in BINARY or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for cat, ps in pats.items():
            n = sum(len(p.findall(text)) for p in ps)
            if n:
                hits[(f, cat)] += n
    report = "; ".join(f"{f} {cat} {n}" for (f, cat), n in sorted(hits.items()))
    assert not hits, f"private wording in tracked files (path, category, count): {report}"


def test_guardian_private_is_not_tracked():
    assert not [f for f in _tracked_files() if f.startswith("guardian-private/")]
