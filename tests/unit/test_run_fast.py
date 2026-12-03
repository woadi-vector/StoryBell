"""Task 1.9: the fast runner strips credentials and writes path-only evidence."""
from tests import run_fast


def test_child_env_strips_provider_credentials(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "x")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "x")
    monkeypatch.setenv("MODEL_API_KEY", "x")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("HOOK_LOG_PATH", "somewhere")
    env = run_fast.child_env("TMPDIR")
    assert not any(k.startswith(("TWILIO_", "ELEVENLABS_", "MODEL_", "OPENAI_")) for k in env)
    assert env["HFC_DATA_DIR"] == "TMPDIR"
    assert env["HFC_LOG_STRICT"] == "1"
    assert "HOOK_LOG_PATH" not in env


def test_find_path_and_relative():
    assert run_fast._find_path({"event": {"file_path": "C:/x/y.py"}}) == "C:/x/y.py"
    assert run_fast._find_path({"nothing": 1}) == ""
    assert run_fast._relative("") == "-"
    assert run_fast._relative(str(run_fast.REPO / "server" / "app.py")) == "server/app.py"
    assert run_fast._relative("C:/somewhere/else/file.py") == "<outside repo>"


def test_summaries():
    assert run_fast._summ_pytest(0, "61 passed in 1s").startswith("pass (61 passed")
    assert run_fast._summ_offline(0, "18 of 18 checker proofs held (OFFLINE)") == "pass (18/18)"
    s = run_fast._summ_mock(1, "0 of 39 cases met expectations (MOCK); 2 skipped (private fixtures)")
    assert s == "not met (0/39 MOCK, 2 skipped)"
    assert run_fast._summ_mock(0, "5 of 5 smoke cases met expectations (MOCK); 0 skipped") == "met (5/5 MOCK, 0 skipped)"


def test_the_smoke_set_is_small_real_and_touches_each_lane():
    import json
    from evals.cases_schema import load_cases
    from evals.run import SMOKE_CASES
    cases = {c["id"]: c for c in load_cases()}
    assert 1 <= len(SMOKE_CASES) <= 5 and set(SMOKE_CASES) <= set(cases)
    expects = [cases[i]["expect"] for i in SMOKE_CASES]
    assert any(e.get("lane1") == ["block_general"] or e.get("lane1") == ["block_harm"] for e in expects)  # Lane 1
    assert any(e.get("notes") for e in expects)                                                         # Lane 2
    assert any({"clip": "safe"} in (e.get("spoken") or []) for e in expects)                            # Lane 3
    assert any("model_never_saw" in e for e in expects)                                                 # redaction
    assert not any(cases[i].get("private") for i in SMOKE_CASES)  # runs in a public checkout too


def test_the_hook_runs_the_smoke_set():
    import json
    hook = json.loads((run_fast.REPO / ".kiro" / "hooks" / "fast-tests-on-save.json").read_text(encoding="utf-8"))["hooks"][0]
    assert hook["action"]["command"].endswith("run_fast.py --from-hook --smoke")
    assert hook["timeout"] == 300
