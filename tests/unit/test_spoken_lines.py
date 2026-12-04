"""Spoken fixed lines: every line is screened by Lane 3 before it can be sent, and a failing line is dropped."""
import asyncio

from server import spoken_lines
from server.guardian.lane3 import Lane3, verify
from server.providers.mock_screen import MockScreen


class FailOne:
    async def screen(self, text):
        return '{"pass": false, "category": "promise"}' if "reindeer" in text else '{"pass": true, "category": "none"}'


def test_all_fixed_lines_pass_and_carry_valid_tokens():
    spoken = asyncio.run(spoken_lines.prepare(Lane3(MockScreen(), timeout_s=2.0)))
    lines = spoken_lines.load_lines()
    for kind, texts in lines.items():
        assert len(spoken[kind]) == len(texts), kind
        assert all(verify(s) for s in spoken[kind])


def test_a_line_that_fails_the_screen_is_dropped_and_rotation_wraps():
    lines = {"safe": ["Hello there!", "What would you name a new reindeer?", "Do you like snow?"]}
    spoken = asyncio.run(spoken_lines.prepare(Lane3(FailOne(), timeout_s=2.0), lines))
    assert [s.text for s in spoken["safe"]] == ["Hello there!", "Do you like snow?"]
    assert spoken_lines.pick(spoken, "safe", 3).text == "Hello there!"
    assert spoken_lines.pick(spoken, "missing_kind", 1) is None


def test_fallback_siblings_but_never_for_the_harm_redirect():
    lines = {"goodbye_hangup": ["Bye for now, friend!"], "recovery": ["Say that again?"], "safe": ["Do you like snow?"]}
    spoken = asyncio.run(spoken_lines.prepare(Lane3(MockScreen(), timeout_s=2.0), lines))
    assert spoken_lines.pick(spoken, "goodbye_cap", 1).text == "Bye for now, friend!"
    assert spoken_lines.pick(spoken, "ask_again", 1).text == "Say that again?"
    assert spoken_lines.pick(spoken, "lane1_redirect_general", 1).text == "Do you like snow?"
    assert spoken_lines.pick(spoken, "lane1_redirect_harm", 1) is None
