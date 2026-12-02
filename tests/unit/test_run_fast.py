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
