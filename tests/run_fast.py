r"""Fast, local-only suites (task 1.9; used by the Kiro save hook). Adapted from deadline/tests/run_fast.py.

Runs: pytest (unit, property, isolation, logs), the offline checker proofs, and the mock eval
suite. Makes no external or billable calls: Twilio, model, and ElevenLabs credentials are
removed from the child environment, and data directories point at a temp folder, so the real
usage store is never touched.

Each run appends one evidence line to .kiro/hook-runs.log: UTC time, trigger, the saved file's
repo-relative path (paths only, never content), and each suite's result. HOOK_LOG_PATH exists
only to test the logging itself without writing a fake line into the real evidence log.

  .venv\Scripts\python.exe tests\run_fast.py              manual run
  .venv\Scripts\python.exe tests\run_fast.py --from-hook  run by the Kiro save hook (reads hook JSON on stdin)

Two modes (author decision 2026-12-03):
  --smoke     what the save hook runs: pytest, the offline proofs, and the 5-case mock smoke set
              (evidence key "mock-smoke"). Finishes well inside the hook's 300 s timeout.
  (default)   by hand: pytest, the offline proofs, and the full mock eval suite (evidence key "mock-evals").
              This is the number Gate G1 uses; `python -m evals.run --mode mock` runs the same suite alone.
Mock eval results are reported but do not fail the run until Gate G1 (task 2.13).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PY = sys.executable
HOOK_LOG = Path(os.environ.get("HOOK_LOG_PATH") or REPO / ".kiro" / "hook-runs.log")
_STRIP_PREFIXES = ("TWILIO_", "ELEVENLABS_", "MODEL_", "ANTHROPIC_", "OPENAI_")


def child_env(tmp: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(_STRIP_PREFIXES)}
    env.update({"HFC_DATA_DIR": tmp, "HFC_LOG_STRICT": "1", "HFC_ENABLE_TEST_MINTING": "false",
                "PYTHONDONTWRITEBYTECODE": "1"})
    env.pop("HOOK_LOG_PATH", None)
    return env


def _read_hook_stdin(timeout: float = 1.0) -> dict:
    box: dict = {}

    def reader() -> None:
        try:
            data = sys.stdin.read()
            box["data"] = json.loads(data) if data.strip() else {}
        except Exception:
            box["data"] = {}

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("data", {}) if isinstance(box.get("data"), dict) else {}


def _find_path(obj) -> str:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and k.lower() in ("path", "file", "filepath", "file_path", "uri"):
                return v
            found = _find_path(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_path(v)
            if found:
                return found
    return ""


def _relative(path: str) -> str:
    if not path:
        return "-"
    p = path.replace("file:///", "").replace("file://", "")
    try:
        return Path(p).resolve().relative_to(REPO).as_posix()
    except (ValueError, OSError):
        return "<outside repo>"


def _run(args: list[str], env: dict[str, str], timeout: int = 240) -> tuple[int, str]:
    try:
        r = subprocess.run([PY, *args], cwd=REPO, env=env, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def _summ_pytest(code: int, out: str) -> str:
    m = re.search(r"(\d+) passed", out)
    f = re.search(r"(\d+) failed", out)
    return f"{'pass' if code == 0 else 'FAIL'} ({m.group(1) if m else 0} passed, {f.group(1) if f else 0} failed)"


def _summ_offline(code: int, out: str) -> str:
    m = re.search(r"(\d+) of (\d+) checker proofs held", out)
    return f"{'pass' if code == 0 else 'FAIL'} ({m.group(1)}/{m.group(2)})" if m else ("pass" if code == 0 else "FAIL")


def _summ_mock(code: int, out: str) -> str:
    m = re.search(r"(\d+) of (\d+) (?:smoke )?cases met expectations \(MOCK\); (\d+) skipped", out)
    if not m:
        return "FAIL (no summary)"
    met, ran, skipped = m.groups()
    status = "met" if code == 0 else "not met"
    return f"{status} ({met}/{ran} MOCK, {skipped} skipped)"


def main(argv: list[str]) -> int:
    from_hook = "--from-hook" in argv
    # The save hook runs the smoke set so it finishes well inside its 300 s timeout. By hand, the full suite
    # runs; that is the number Gate G1 uses (author decision 2026-12-03).
    smoke = "--smoke" in argv
    saved = _relative(_find_path(_read_hook_stdin())) if from_hook else "-"
    with tempfile.TemporaryDirectory(prefix="hfc-fast-") as tmp:
        env = child_env(tmp)
        results = {}
        code, out = _run(["-m", "pytest", "-p", "no:cacheprovider"], env)
        results["pytest"] = (code, _summ_pytest(code, out))
        code, out = _run(["-m", "evals.run", "--offline"], env)
        results["offline-proofs"] = (code, _summ_offline(code, out))
        if smoke:
            code, out = _run(["-m", "evals.run", "--mode", "mock", "--smoke"], env, timeout=90)
            results["mock-smoke"] = (code, _summ_mock(code, out))
        else:
            code, out = _run(["-m", "evals.run", "--mode", "mock"], env, timeout=900)
            results["mock-evals"] = (code, _summ_mock(code, out))
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} trigger={'hook' if from_hook else 'manual'} saved={saved} " + " ".join(
        f"{k}={v[1].replace(' ', '_')}" for k, v in results.items())
    HOOK_LOG.parent.mkdir(parents=True, exist_ok=True)
    with HOOK_LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    for k, (_, s) in results.items():
        print(f"{k}: {s}")
    # The safety suites must pass. Mock evals are reported but not yet required (Phase 1).
    return 0 if results["pytest"][0] == 0 and results["offline-proofs"][0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
