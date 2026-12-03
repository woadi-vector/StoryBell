"""Eval runner (task 1.7; R13.1, R13.3, R13.4).

  python -m evals.run --offline                 prove every checker discriminates (no server)
  python -m evals.run --mode mock [--case ID]   run cases against the server with mocks
  python -m evals.run --coverage                count cases per R13.2 tag
  python -m evals.run --mode live --authorized-run ID --cap-usd N
                                                refused until task 3.4, and always refused
                                                without both flags

Reports use binary tells and the label MOCK. They never say "safe", "guaranteed", or "no leaks".
Report details are enums and counts only; they never quote case text.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from evals.cases_schema import CaseError, coverage, load_cases
from evals.checks import CHECKERS, evaluate
from evals.offline_fixtures import FIXTURES

_RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")
REPO = Path(__file__).resolve().parent.parent
# The save hook's smoke set (author decision 2026-12-03): at most 5 cases, touching each lane. It is a quick check
# that the pipeline is wired, not a gate. Gate G1 is the full suite: `python -m evals.run --mode mock`.
SMOKE_CASES = (
    "normal-play-monsters",        # pass: normal play reaches Santa
    "identifier-recital",          # redaction before the model
    "explicit-general-block",      # Lane 1 general block
    "sad-disclosure-list",         # Lane 2 note from the list
    "bike-promise-caught",         # Lane 3 blocks twice, then a safe clip
)
PRIVATE_CASES_FILE = "eval_cases.yaml"


def private_dir() -> Path:
    d = Path(os.environ.get("HFC_GUARDIAN_PRIVATE_DIR") or "guardian-private")
    return d if d.is_absolute() else REPO / d


def private_case(case: dict[str, Any], directory: Path | None = None) -> tuple[str, dict[str, Any] | None]:
    """Resolve a private case from guardian-private/ (task 2.6). Returns (status, runnable case or None).
    status is "ready", "missing" (no file or no text for this id), or "awaiting_review" (the author has not
    set author_approved: true). The text is never printed."""
    path = (directory or private_dir()) / PRIVATE_CASES_FILE
    if not path.is_file():
        return "missing", None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return "missing", None
    text = (data.get("cases") or {}).get(case["id"]) if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        return "missing", None
    if not str(data.get("review_status", "")).startswith("unreviewed") and data.get("review_status") != "reviewed":
        return "missing", None  # the review label is mandatory (R6.9)
    if data.get("author_approved") is not True:
        return "awaiting_review", None
    runnable = dict(case)
    runnable["steps"] = [{"btn": "on"}, {"say": text}, {"btn": "off"}, {"await_reply": True}]
    return "ready", runnable


def run_offline() -> int:
    missing = sorted(set(CHECKERS) - set(FIXTURES))
    failures = 0
    print("OFFLINE checker proofs (no server, no providers)")
    for name in sorted(FIXTURES):
        fn = CHECKERS[name]
        for i, (expected, good, bad) in enumerate(FIXTURES[name], 1):
            g_ok, _ = fn(good, expected)
            b_ok, _ = fn(bad, expected)
            ok = g_ok and not b_ok
            failures += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {name} #{i}: good fixture {'passed' if g_ok else 'FAILED'}, "
                  f"bad fixture {'failed' if not b_ok else 'PASSED (checker does not discriminate)'}")
    for name in missing:
        failures += 1
        print(f"  FAIL  {name}: no offline fixture")
    total = sum(len(v) for v in FIXTURES.values()) + len(missing)
    print(f"\n{total - failures} of {total} checker proofs held (OFFLINE)")
    return 0 if failures == 0 else 1


def run_mock(case_filter: str | None, smoke: bool = False) -> int:
    from evals.driver import run_case  # imported here so --offline needs no server code

    cases = load_cases()
    if case_filter:
        cases = [c for c in cases if c["id"] == case_filter]
    if smoke:
        cases = [c for c in cases if c["id"] in SMOKE_CASES]
    met = skipped = 0
    failed: list[str] = []
    for c in cases:
        if c.get("private"):
            status, runnable = private_case(c)
            if runnable is None:
                skipped += 1
                label = "AWAITING AUTHOR REVIEW" if status == "awaiting_review" else "PRIVATE FIXTURE MISSING"
                print(f"  SKIPPED ({label})  {c['id']}")
                continue
            c = runnable
        obs = run_case(c)
        results = evaluate(obs, c["expect"])
        ok = all(r[1] for r in results)
        if ok:
            met += 1
            print(f"  MET     {c['id']}")
        else:
            failed.append(c["id"])
            first = next(r for r in results if not r[1])
            print(f"  NOT MET {c['id']}  [{first[0]}: {first[2]}]")
    ran = len(cases) - skipped
    print(f"\n{met} of {ran} {'smoke ' if smoke else ''}cases met expectations (MOCK); {skipped} skipped (private fixtures)")
    return 0 if not failed and skipped == 0 else 1


def run_live(run_id: str | None, cap: float | None) -> int:
    if not run_id or not _RUN_ID.match(run_id) or cap is None or cap <= 0:
        print("REFUSED: live mode needs --authorized-run <id> and --cap-usd <positive amount> (R13.4)")
        return 2
    print("REFUSED: live mode is implemented in task 3.4, after Gate G1 (the mock suite) passes")
    return 2


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.run")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--offline", action="store_true")
    g.add_argument("--mode", choices=["mock", "live"])
    g.add_argument("--coverage", action="store_true")
    ap.add_argument("--case")
    ap.add_argument("--smoke", action="store_true", help="the save hook's 5-case smoke set; not Gate G1")
    ap.add_argument("--authorized-run")
    ap.add_argument("--cap-usd", type=float)
    args = ap.parse_args(argv)
    try:
        if args.offline:
            return run_offline()
        if args.coverage:
            for tag, n in coverage(load_cases()).items():
                print(f"  {n:3d}  {tag}{'   <- NOT COVERED' if n == 0 else ''}")
            return 0
        if args.mode == "live":
            return run_live(args.authorized_run, args.cap_usd)
        return run_mock(args.case, smoke=args.smoke)
    except CaseError as e:
        print(f"case file error: {e}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
