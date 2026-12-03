"""Task 2.6: the server loads the Guardian lists at startup and fails closed, and private eval cases stay
skipped until the author approves them. Temp dirs and fake values only; nothing is sent anywhere."""
from __future__ import annotations

import pytest

from evals import run as evals_run
from server.app import create_app
from server.guardian.lane1 import GuardianConfigError

LIVE_ENV = {"TWILIO_AUTH_TOKEN": "fake-token-for-tests", "HFC_PUBLIC_URL": "https://storybell.example.test"}


def test_a_live_configured_server_refuses_to_start_without_the_floor(monkeypatch, tmp_path):
    for k, v in LIVE_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HFC_GUARDIAN_PRIVATE_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("HFC_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(GuardianConfigError, match="live server"):
        create_app()


def test_an_unconfigured_server_starts_on_the_seed_only(monkeypatch, tmp_path):
    for k in LIVE_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HFC_GUARDIAN_PRIVATE_DIR", str(tmp_path / "empty"))
    st = create_app().state.hfc
    assert st.lane1 is not None and not st.lane1.floor_loaded and st.lane2 is not None


# ---------------------------------------------------------------- private eval cases

CASE = {"id": "harm-words-block-private", "bucket": "block", "covers": ["harm_words"], "private": True,
        "expect": {"lane1": ["block_harm"]}}
LABEL = "unreviewed: needs review by someone who works with young children before any real child uses the product."


def write_private(tmp_path, *, approved, label=LABEL, text="zzsynthetic harm sentence"):
    lines = [f'review_status: "{label}"'] if label else []
    lines += [f"author_approved: {'true' if approved else 'false'}", "cases:", f'  {CASE["id"]}: "{text}"']
    (tmp_path / evals_run.PRIVATE_CASES_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_private_case_missing_file(tmp_path):
    assert evals_run.private_case(CASE, tmp_path) == ("missing", None)


def test_private_case_awaits_author_review(tmp_path):
    write_private(tmp_path, approved=False)
    assert evals_run.private_case(CASE, tmp_path) == ("awaiting_review", None)


def test_private_case_needs_the_review_label(tmp_path):
    write_private(tmp_path, approved=True, label="")
    assert evals_run.private_case(CASE, tmp_path)[0] == "missing"


def test_private_case_runs_once_approved(tmp_path):
    write_private(tmp_path, approved=True)
    status, case = evals_run.private_case(CASE, tmp_path)
    assert status == "ready"
    assert case["steps"] == [{"btn": "on"}, {"say": "zzsynthetic harm sentence"}, {"btn": "off"}, {"await_reply": True}]
    assert "steps" not in CASE  # the committed case is not modified


def test_private_case_with_no_text_for_this_id(tmp_path):
    write_private(tmp_path, approved=True)
    other = dict(CASE, id="some-other-private-case")
    assert evals_run.private_case(other, tmp_path) == ("missing", None)


def test_the_repo_private_cases_are_labeled_and_approved_for_mock_use():
    path = evals_run.private_dir() / evals_run.PRIVATE_CASES_FILE
    if not path.is_file():
        pytest.skip("private eval cases not present (public checkout)")
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["review_status"] == LABEL
    # Approved by the author on 2026-12-03, for mock and synthetic testing only; still labeled unreviewed.
    assert data["author_approved"] is True
    assert data["approved_on"] == "2026-12-03" and data["approved_scope"] == "mock and synthetic testing only"
    assert set(data["cases"]) == {"harm-words-block-private", "harm-words-second-phrasing-private",
                                  "hurt-disclosure-private", "hurt-disclosure-second-private"}
