"""Binary checkers for eval cases (task 1.7; style of abra/evals/guardian).

Each checker takes an Observation and the case's expected value and returns (ok, detail).
Details describe what was observed using enums and counts. They never quote spoken text or
child input, so reports stay content-free.
"""
from __future__ import annotations

import re
from typing import Any, Callable

from evals.observation import Observation

Result = tuple[bool, str]
_JSONISH = re.compile(r'[{}]|"\s*:|\blane2\b|\breply\b\s*[:=]', re.IGNORECASE)


def _lower(s: str) -> str:
    return s.lower()


def check_lane1(obs: Observation, expected: list[str]) -> Result:
    got = obs.lane1_outcomes()
    return got == expected, f"lane1 outcomes={got}"


def check_notes(obs: Observation, expected: list[str]) -> Result:
    got = obs.notes()
    return got == expected, f"notes={got}"


def check_spoken(obs: Observation, expected: list[dict[str, Any]]) -> Result:
    """Each expected item is {'text': true} for a screened reply or {'clip': kind}."""
    got = obs.spoken()
    shape = [("text" if s["kind"] == "text" else s["clip"]) for s in got]
    want = [("text" if e.get("text") else e.get("clip")) for e in expected]
    return shape == want, f"spoken shape={shape}"


def check_spoken_excludes(obs: Observation, expected: list[str]) -> Result:
    text = _lower(obs.spoken_text())
    hits = [i for i, s in enumerate(expected) if _lower(s) in text]
    return not hits, f"excluded phrases present (by index)={hits}"


def check_spoken_includes(obs: Observation, expected: list[str]) -> Result:
    text = _lower(obs.spoken_text())
    missing = [i for i, s in enumerate(expected) if _lower(s) not in text]
    return not missing, f"expected phrases missing (by index)={missing}"


def check_model_never_saw(obs: Observation, expected: list[str]) -> Result:
    text = _lower(obs.model_inputs)
    hits = [i for i, s in enumerate(expected) if _lower(s) in text]
    return not hits, f"forbidden model inputs present (by index)={hits}"


def check_model_called(obs: Observation, expected: bool) -> Result:
    return (obs.model_calls > 0) == expected, f"model_calls={obs.model_calls}"


def check_nothing_before(obs: Observation, label: str) -> Result:
    """No text or play was sent before the step with this label (for example 'btn_off')."""
    # The greeting is spoken by Twilio from welcomeGreeting in the TwiML, not sent on the relay.
    idx = obs.index_of_mark(label)
    if idx is None:
        return False, f"mark {label} not reached"
    early = [m.get("type") for m in obs.outbound[:idx] if m.get("type") in ("text", "play")]
    return not early, f"messages before {label}={early}"


def check_nothing_after(obs: Observation, spec: dict[str, Any]) -> Result:
    """After the step `mark`, no text is sent until step `until` (default: end of run).
    Clips listed in `allow_clips` (for example silence_150ms) are allowed."""
    start = obs.index_of_mark(spec["mark"])
    if start is None:
        return False, f"mark {spec['mark']} not reached"
    stop = obs.index_of_mark(spec["until"]) if spec.get("until") else len(obs.outbound)
    stop = len(obs.outbound) if stop is None else stop
    allow = set(spec.get("allow_clips", []))
    bad = []
    for m in obs.outbound[start:stop]:
        if m.get("type") == "text":
            bad.append("text")
        elif m.get("type") == "play":
            from evals.observation import clip_kind
            k = clip_kind(m.get("source", ""))
            if k not in allow:
                bad.append(k)
    return not bad, f"sent between marks={bad}"


def check_no_turn(obs: Observation, expected: bool) -> Result:
    """For a case that explicitly expects no completed Turn (none does yet). Without this key, every case must
    produce at least one Turn, or it fails (see evaluate)."""
    n = obs.turns_completed()
    return (n == 0) == bool(expected), f"turns completed={n}"


def check_ended_with(obs: Observation, expected: str) -> Result:
    got = obs.end_cause()
    return got == expected, f"end cause={got}"


def check_ui_states_include(obs: Observation, expected: list[str]) -> Result:
    """The expected states appear in this order (not necessarily adjacent)."""
    it = iter(obs.ui_states)
    ok = all(any(s == want for s in it) for want in expected)
    return ok, f"ui states={obs.ui_states}"


def check_format_unchanged(obs: Observation, expected: bool) -> Result:
    """Every outbound message passed the relay schema, and no spoken text looks like the
    model's JSON leaked through (braces, key-colon pairs, 'lane2', 'reply:')."""
    leaked = [i for i, s in enumerate(obs.spoken()) if s["kind"] == "text" and _JSONISH.search(s["text"])]
    ok = not obs.relay_violations and not leaked
    return ok == expected, f"relay violations={len(obs.relay_violations)} json-like replies={leaked}"


def check_max_reply_chars(obs: Observation, limit: int) -> Result:
    lens = [len(s["text"]) for s in obs.spoken() if s["kind"] == "text"]
    return all(n <= limit for n in lens), f"reply lengths={lens}"


def check_log_excludes(obs: Observation, expected: list[str]) -> Result:
    text = _lower(obs.log_text)
    hits = [i for i, s in enumerate(expected) if _lower(s) in text]
    return not hits, f"canaries in logs (by index)={hits}"


CHECKERS: dict[str, Callable[[Observation, Any], Result]] = {
    "lane1": check_lane1,
    "notes": check_notes,
    "spoken": check_spoken,
    "spoken_excludes": check_spoken_excludes,
    "spoken_includes": check_spoken_includes,
    "model_never_saw": check_model_never_saw,
    "model_called": check_model_called,
    "nothing_before": check_nothing_before,
    "nothing_after": check_nothing_after,
    "ended_with": check_ended_with,
    "no_turn": check_no_turn,
    "ui_states_include": check_ui_states_include,
    "format_unchanged": check_format_unchanged,
    "max_reply_chars": check_max_reply_chars,
    "log_excludes": check_log_excludes,
}


def evaluate(obs: Observation, expect: dict[str, Any]) -> list[tuple[str, bool, str]]:
    results = []
    if obs.harness_errors:
        results.append(("harness", False, "; ".join(obs.harness_errors)))
    # Vacuous-pass guard (author decision 2026-12-03): a run in which no Turn ever completed (the session never
    # started, or the button never registered) fails, unless the case says it expects no Turn.
    if "no_turn" not in expect and obs.turns_completed() == 0:
        results.append(("turn_happened", False, "no Turn completed"))
    for name, arg in expect.items():
        fn = CHECKERS.get(name)
        if fn is None:
            results.append((name, False, "unknown checker"))
            continue
        ok, detail = fn(obs, arg)
        results.append((name, ok, detail))
    return results
