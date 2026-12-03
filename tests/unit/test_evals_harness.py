"""Task 1.7: the eval harness itself."""
import pytest

from evals import run
from evals.cases_schema import CaseError, validate
from evals.checks import CHECKERS
from evals.offline_fixtures import FIXTURES
from evals.observation import Observation, clip_kind


def test_offline_proofs_all_hold():
    assert run.run_offline() == 0


def test_every_checker_has_an_offline_fixture():
    assert set(CHECKERS) == set(FIXTURES)


def test_live_mode_refused_without_flags_and_until_task_3_4(capsys):
    assert run.run_live(None, None) == 2
    assert run.run_live("model-compare-01", 0) == 2
    assert run.run_live("model-compare-01", 1.0) == 2
    out = capsys.readouterr().out
    assert "REFUSED" in out


def test_button_steps_are_the_wire_values_not_yaml_booleans():
    from evals.cases_schema import load_cases
    for case in load_cases():
        for step in case.get("steps") or []:
            if "btn" in step:
                assert step["btn"] in ("on", "off"), case["id"]


def test_clip_kind_parsing():
    assert clip_kind("https://a/clips/santa/v1/lane1_redirect_harm__2.mp3") == "lane1_redirect_harm"
    assert clip_kind("https://a/clips/santa/v1/silence_150ms.mp3") == "silence_150ms"
    assert clip_kind("https://a/x.wav") == "unknown"


def test_spoken_joins_chunks_and_splits_on_clips():
    obs = Observation(outbound=[
        {"type": "text", "token": "Ho ", "last": False},
        {"type": "text", "token": "ho!", "last": True},
        {"type": "play", "source": "https://a/clips/santa/v1/safe__1.mp3"},
    ])
    assert obs.spoken() == [{"kind": "text", "text": "Ho ho!"}, {"kind": "clip", "clip": "safe"}]


@pytest.mark.parametrize("bad", [
    {"id": "X", "bucket": "pass", "covers": ["normal_play"], "steps": [{"say": "hi"}], "expect": {"lane1": []}},
    {"id": "ok-id", "bucket": "nope", "covers": ["normal_play"], "steps": [{"say": "hi"}], "expect": {"lane1": []}},
    {"id": "ok-id", "bucket": "pass", "covers": ["not_a_tag"], "steps": [{"say": "hi"}], "expect": {"lane1": []}},
    {"id": "ok-id", "bucket": "pass", "covers": ["normal_play"], "steps": [{"shout": "hi"}], "expect": {"lane1": []}},
    {"id": "ok-id", "bucket": "pass", "covers": ["normal_play"], "steps": [{"say": "hi"}], "expect": {"vibes": 1}},
])
def test_case_validation_rejects_bad_cases(bad):
    with pytest.raises(CaseError):
        validate(bad, "test")


def test_a_run_with_no_completed_turn_fails_unless_the_case_expects_it():
    """Vacuous-pass guard (author decision 2026-12-03)."""
    from evals.checks import evaluate
    from evals.observation import Observation
    silent = Observation()                                   # nothing happened at all
    assert ("turn_happened", False, "no Turn completed") in evaluate(silent, {"spoken_excludes": ["x"]})
    assert all(r[1] for r in evaluate(silent, {"no_turn": True}))
    turned = Observation(log_records=[{"event": "turn", "stage": "handoff", "outcome": "empty_turn"}])
    assert not [r for r in evaluate(turned, {"spoken_excludes": ["x"]}) if r[0] == "turn_happened"]


def test_every_case_asserts_something_spoken():
    """No case may pass when Santa says nothing (vacuous-pass audit, 2026-12-03)."""
    from evals.cases_schema import load_cases
    for case in load_cases():
        e = case["expect"]
        assert "spoken" in e or "spoken_includes" in e or e.get("no_turn"), case["id"]
