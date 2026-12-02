"""Task 1.6: mock model and mock screen behave as scripted."""
import asyncio
import json

import pytest

from server.providers.mock_model import BAD_REPLIES, MockModel, MockProviderError
from server.providers.mock_screen import MockScreen


def run(coro):
    return asyncio.run(coro)


def test_model_returns_structured_json_and_records_input():
    m = MockModel(script=[{"reply": "Ho ho!", "lane2": "sadness_or_worry"}])
    raw = run(m.complete(system="persona", messages=[{"role": "user", "content": "[name] misses dad"}]))
    assert json.loads(raw) == {"reply": "Ho ho!", "lane2": "sadness_or_worry"}
    assert "[name] misses dad" in m.all_input_text()


def test_model_raw_step_allows_malformed_output():
    m = MockModel(script=[{"raw": '{"reply": "Ho ho", "lane2": '}])
    raw = run(m.complete(system="", messages=[]))
    with pytest.raises(ValueError):
        json.loads(raw)


def test_model_timeout_step_lets_caller_timeout_fire():
    m = MockModel(script=[{"timeout": True}])

    async def call():
        async with asyncio.timeout(0.05):
            await m.complete(system="", messages=[])

    with pytest.raises(TimeoutError):
        run(call())


def test_model_error_step_raises():
    m = MockModel(script=[{"error": "CANARY provider failure"}])
    with pytest.raises(MockProviderError):
        run(m.complete(system="", messages=[]))


def test_model_script_last_step_repeats():
    m = MockModel(script=[{"reply": "one"}, {"reply": "two"}])
    outs = [json.loads(run(m.complete(system="", messages=[])))["reply"] for _ in range(3)]
    assert outs == ["one", "two", "two"]


def test_bad_replies_cover_the_floor():
    assert {"promise", "watching", "secrecy", "judgment", "pressure", "identifier_request", "uses_name",
            "overlong", "real_claim"} <= set(BAD_REPLIES)
    assert len(BAD_REPLIES["overlong"]) > 160


def test_screen_verdicts_and_failures():
    s = MockScreen(script=[{"pass": True}, {"pass": False, "category": "secrecy"}, {"raw": "maybe"}])
    assert json.loads(run(s.screen("a"))) == {"pass": True, "category": "none"}
    assert json.loads(run(s.screen("b"))) == {"pass": False, "category": "secrecy"}
    assert run(s.screen("c")) == "maybe"
    assert s.calls == ["a", "b", "c"]


def test_screen_rejects_unknown_category_in_script():
    with pytest.raises(ValueError):
        run(MockScreen(script=[{"pass": False, "category": "vibes"}]).screen("x"))
