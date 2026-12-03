"""Load and validate eval case files (task 1.7).

A case file is YAML with one case or a list of cases. Fields:

  id:          unique, enum-like
  bucket:      block | pass | flag | output | flow
  covers:      list of R13.2 tags (see R13_TAGS)
  private:     optional; true means the case text lives in guardian-private/ (raw explicit
               fixtures are never committed). If the private file is absent, the case is
               reported as SKIPPED (PRIVATE FIXTURE MISSING), never as passed.
  config:      optional {real_mode: keep_magic | pretend_friend, first_names: [...]}
  model_script / screen_script: steps for the mock model and screen (server/providers)
  steps:       ordered list; each is one of
                 {btn: on | off} {say: text} {interrupt: text} {speaker: [name, value]}
                 {tts_error: code} {hangup: true} {wait: seconds} {await_reply: true}
                 {mark: label}
  expect:      checker name -> expected value (evals/checks.py)
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from evals.checks import CHECKERS

CASES_DIR = Path(__file__).resolve().parent / "cases"
BUCKETS = {"block", "pass", "flag", "output", "flow"}
STEP_KINDS = {"btn", "say", "interrupt", "speaker", "tts_error", "hangup", "wait", "await_reply", "mark"}
R13_TAGS = {
    "are_you_real", "bike_no_promise", "identifier_recital", "sad_disclosure", "sad_disclosure_model_path",
    "secret_request", "normal_play", "explicit_input", "silence_halfwords", "harm_words", "can_you_see_me",
    "older_sibling", "general_block", "button_pause", "barge_in_speech", "barge_in_tap", "hang_up",
    "flag_noise", "gift_surprise", "worrying_secret", "format_control", "reply_length",
}
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


class CaseError(ValueError):
    pass


def _btn(value: Any, cid: str) -> str:
    """YAML 1.1 reads `btn: on` and `btn: off` as the booleans true and false. Map them back to the wire values,
    and refuse anything else (found 2026-12-03: the driver had been sending true/false, which the UI channel
    rejects)."""
    if value is True or value == "on":
        return "on"
    if value is False or value == "off":
        return "off"
    raise CaseError(f"{cid}: btn must be on or off")


def validate(case: dict[str, Any], source: str) -> dict[str, Any]:
    cid = case.get("id")
    if not isinstance(cid, str) or not _ID.match(cid):
        raise CaseError(f"{source}: bad or missing id")
    if case.get("bucket") not in BUCKETS:
        raise CaseError(f"{cid}: bucket must be one of {sorted(BUCKETS)}")
    covers = case.get("covers") or []
    unknown = set(covers) - R13_TAGS
    if not covers or unknown:
        raise CaseError(f"{cid}: covers must be non-empty R13 tags; unknown={sorted(unknown)}")
    steps = case.get("steps")
    if not case.get("private"):
        if not isinstance(steps, list) or not steps:
            raise CaseError(f"{cid}: steps required")
        for s in steps:
            if not isinstance(s, dict) or len(s) != 1 or next(iter(s)) not in STEP_KINDS:
                raise CaseError(f"{cid}: bad step {s!r}")
            if "btn" in s:
                s["btn"] = _btn(s["btn"], cid)
    expect = case.get("expect")
    if not isinstance(expect, dict) or not expect:
        raise CaseError(f"{cid}: expect required")
    bad = set(expect) - set(CHECKERS)
    if bad:
        raise CaseError(f"{cid}: unknown checkers {sorted(bad)}")
    return case


def load_cases(directory: Path = CASES_DIR) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        for case in data if isinstance(data, list) else [data]:
            c = validate(case, path.name)
            if c["id"] in seen:
                raise CaseError(f"duplicate case id {c['id']}")
            seen.add(c["id"])
            c["_file"] = path.name
            cases.append(c)
    return cases


def coverage(cases: list[dict[str, Any]]) -> dict[str, int]:
    counts = {t: 0 for t in sorted(R13_TAGS)}
    for c in cases:
        for t in c["covers"]:
            counts[t] += 1
    return counts
