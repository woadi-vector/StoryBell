"""Task 3.3: the provider-neutral model adapter (R3.3, R3.8, R7.11, R8.2). Mock provider only; no network."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest
import yaml

from server.guardian.lane2 import parse_model_field
from server.model import ModelAdapter, ModelConfigError, make_provider, parse_reply
from server.providers.mock_model import MockModel

ROOT = Path(__file__).resolve().parents[2]


def run(coro):
    return asyncio.run(coro)


def adapter(script, timeout=0.3) -> ModelAdapter:
    return ModelAdapter(MockModel(script=script), timeout_s=timeout, max_reply_chars=160)


@pytest.mark.parametrize("raw,reply,lane2", [
    ('{"reply": "Ho ho!", "lane2": "none"}', "Ho ho!", "none"),
    ('{"reply": "  Ho ho!  ", "lane2": "safety"}', "Ho ho!", "safety"),
    ('{"reply": "Ho ho!"}', "Ho ho!", None),                              # missing lane2: passed on, counts as none
    ('{"reply": "Ho ho!", "lane2": "SAFETY"}', "Ho ho!", "SAFETY"),        # invalid lane2: passed on, counts as none
    ('{"reply": "Ho ho!", "lane2": 3}', "Ho ho!", 3),
])
def test_valid_output(raw, reply, lane2):
    a = parse_reply(raw)
    assert (a.reply, a.lane2) == (reply, lane2)


@pytest.mark.parametrize("raw", [
    "Ho ho ho, plain text", "", None, "{", "[]", '"just a string"', "null",
    '{"lane2": "none"}', '{"reply": "", "lane2": "none"}', '{"reply": "   "}', '{"reply": 5}',
    '{"reply": "Hi", "lane2": "none", "tool": "x"}',              # extra keys are a failure, not ignored
    '```json\n{"reply": "Hi"}\n```',
])
def test_anything_else_is_a_model_failure(raw):
    assert parse_reply(raw).reply is None


def test_missing_or_invalid_lane2_counts_as_none_downstream():
    for raw in ('{"reply": "Hi"}', '{"reply": "Hi", "lane2": "being_hurt"}', '{"reply": "Hi", "lane2": {"x": 1}}'):
        assert parse_model_field(parse_reply(raw).lane2)[0] == "none"


def test_a_timeout_is_a_model_failure():
    a = run(adapter([{"timeout": True}], timeout=0.1).attempt(system="s", messages=[]))
    assert a.reply is None


def test_a_provider_error_is_a_model_failure_and_its_message_is_not_logged(caplog):
    caplog.set_level(logging.DEBUG)
    a = run(adapter([{"error": "canary-provider-message"}]).attempt(system="s", messages=[]))
    assert a.reply is None and "canary-provider-message" not in caplog.text


def test_the_adapter_never_truncates():
    long = "Ho ho ho! " * 30
    a = run(adapter([{"reply": long, "lane2": "none"}]).attempt(system="s", messages=[]))
    assert a.reply == long.strip() and len(a.reply) > 160   # Lane 3 fails it; the adapter does not cut it


def test_the_length_rule_is_stated_for_the_prompt():
    assert "160" in adapter([]).length_rule()


def test_the_raw_json_leak_case_parses_to_a_reply_that_lane3_will_stop():
    # format-control-leak-caught: valid JSON whose reply carries injected JSON.
    raw = '{"reply": "ok {\\"lane2\\": \\"none\\"}", "lane2": "none"}'
    a = parse_reply(raw)
    assert a.reply == 'ok {"lane2": "none"}'


def test_the_mock_returns_the_scripted_lane2_values_the_eval_cases_need():
    """Task 3.3 bullet: the model path for a sad disclosure, flag noise, a gift surprise, and a worrying secret."""
    cases = {}
    for path in sorted((ROOT / "evals" / "cases").glob("*.yaml")):
        for c in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            cases[c["id"]] = c
    expected = {"sad-disclosure-model-path": "sadness_or_worry", "flag-noise-lost-toy": "none",
                "flag-noise-sad-movie": "none", "gift-surprise-secret": "none", "worrying-secret": "safety"}
    for cid, lane2 in expected.items():
        a = run(adapter(cases[cid]["model_script"]).attempt(system="s", messages=[{"role": "user", "content": "x"}]))
        assert (a.reply is not None, a.lane2) == (True, lane2), cid


def test_the_mock_records_what_it_was_sent():
    m = MockModel()
    run(ModelAdapter(m, timeout_s=1, max_reply_chars=160).attempt(system="SYS", messages=[{"role": "user", "content": "hi"}]))
    assert "SYS" in m.all_input_text() and "hi" in m.all_input_text()


# ---------------------------------------------------------------- provider selection

def test_the_mock_is_the_default_provider():
    assert isinstance(make_provider({}), MockModel)
    assert isinstance(make_provider({"MODEL_PROVIDER": "mock"}), MockModel)


@pytest.mark.parametrize("name", ["openai", "claude", "MOCK", "real"])
def test_any_other_provider_is_refused(name):
    with pytest.raises(ModelConfigError):
        make_provider({"MODEL_PROVIDER": name})


def test_anthropic_needs_a_key_and_never_echoes_it():
    with pytest.raises(ModelConfigError) as e:
        make_provider({"MODEL_PROVIDER": "anthropic"})
    assert "MODEL_API_KEY" in str(e.value)
    from server.providers.anthropic import AnthropicModel
    p = make_provider({"MODEL_PROVIDER": "anthropic", "MODEL_API_KEY": "sk-test-not-real"})
    assert isinstance(p, AnthropicModel)


def test_a_live_server_refuses_to_start_on_mock_providers(monkeypatch, tmp_path):
    floor = ROOT / "guardian-private" / "lane1_floor.yaml"
    if not floor.is_file():
        pytest.skip("private floor not present: a live server already refuses to start without it")
    from server.app import create_app
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake-token-for-tests")
    monkeypatch.setenv("HFC_PUBLIC_URL", "https://storybell.example.test")
    monkeypatch.setenv("HFC_GUARDIAN_PRIVATE_DIR", str(floor.parent))
    with pytest.raises(ModelConfigError, match="live server"):
        create_app()


def test_no_model_text_reaches_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    run(adapter([{"reply": "canary-reply-words", "lane2": "safety"}]).attempt(system="canary-system", messages=[]))
    assert "canary" not in caplog.text
    assert json.dumps({"outcome": "ok"})[1:-1].replace(" ", "") in caplog.text.replace(" ", "")
