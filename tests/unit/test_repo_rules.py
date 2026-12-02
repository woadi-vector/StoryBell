"""Repository rules that Kiroween and the hackathon rules depend on."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def test_kiro_directory_is_at_the_repo_root():
    assert (ROOT / ".kiro" / "specs").is_dir()
    assert (ROOT / ".kiro" / "steering").is_dir()
    assert (ROOT / ".kiro" / "hooks").is_dir()


@pytest.mark.parametrize("path", [
    ".kiro/hook-runs.log", ".kiro/specs/live-conversation/tasks.md", ".kiro/steering/safety-invariants.md",
    ".kiro/hooks/fast-tests-on-save.json", ".kiro/settings/mcp.json", ".kiro/anything/new/file.md",
])
def test_nothing_under_kiro_is_gitignored(path):
    """Kiroween warns against ignoring /.kiro or any subfolder. Exit code 1 means 'not ignored'."""
    r = _git("check-ignore", "-q", "--no-index", path)
    assert r.returncode == 1, f"{path} is ignored by .gitignore"


def test_gitignore_has_no_kiro_rule():
    lines = [ln.strip() for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
    rules = [ln for ln in lines if ln and not ln.startswith("#")]
    assert not [r for r in rules if ".kiro" in r]


def test_hook_runs_log_is_tracked():
    r = _git("ls-files", "--error-unmatch", ".kiro/hook-runs.log")
    assert r.returncode == 0, "commit .kiro/hook-runs.log: it is the honest record, including failures"
