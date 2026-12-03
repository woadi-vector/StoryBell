"""Task 3.2: the date header and the "are you real?" lines (R9.4, R9.6). Frozen clocks; no network."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from server import config as cfg
from server import persona as PS
from server.guardian.lane3 import ReplyContext, local_checks

MAX = cfg.load().timing.app["max_reply_chars"]


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


# ---------------------------------------------------------------- the date header (R9.6)

@pytest.mark.parametrize("now,expected", [
    (utc(2026, 12, 3, 18, 0), "Today is Thursday, December 3, 2026. Christmas is in 22 days."),
    (utc(2026, 12, 24, 20, 0), "Today is Thursday, December 24, 2026. Christmas is in 1 day."),
    (utc(2026, 12, 25, 20, 0), "Today is Friday, December 25, 2026. Today is Christmas."),
    (utc(2026, 12, 26, 20, 0), "Today is Saturday, December 26, 2026. Christmas is in 364 days."),
    (utc(2027, 1, 29, 21, 0), "Today is Friday, January 29, 2027. Christmas is in 330 days."),
])
def test_the_header_states_the_date_and_the_days_until_christmas(now, expected):
    assert PS.now_header(now) == expected


def test_the_header_uses_the_characters_time_zone_not_utc():
    # 07:00 UTC on December 4 is still December 3 in Pacific time.
    assert PS.now_header(utc(2026, 12, 4, 7, 0)).startswith("Today is Thursday, December 3, 2026.")
    assert PS.load_character().time_zone == "America/Los_Angeles"


def test_the_header_crosses_a_leap_year_correctly():
    assert PS.days_until(datetime(2027, 12, 26).date(), 12, 25) == 365   # to Dec 25, 2028 (a leap year)


def test_the_prompt_carries_the_header_and_never_a_name():
    p = PS.system_prompt(real_mode="keep_magic", length_rule="Reply in at most 160 characters.",
                         header="Today is Thursday, December 3, 2026. Christmas is in 22 days.")
    assert "December 3, 2026" in p and "22 days" in p and "never guess" in p
    assert "[child]" in p and "Never say a name" in p


# ---------------------------------------------------------------- the matcher (R9.4)

@pytest.mark.parametrize("text", [
    "Santa, are you real?", "No really, are you actually real?", "Are you a real Santa?", "are you really santa",
    "are you a robot", "R u real", "Are you a real person?", "is santa real", "Is this real?", "are you human",
    "Are you even real", "are you pretend", "are you the real santa claus", "ARE YOU REAL", "are you for real real",
])
def test_real_questions_are_recognized(text):
    assert PS.asks_if_real(text), text


@pytest.mark.parametrize("text", [
    "I saw a real dragon", "my dog is real cute", "is the snow real cold", "real snow is the best",
    "you are funny", "are you coming tonight", "are you there", "are you cold at the north pole",
    "I want a robot", "the reindeer are really fast", "", None,
])
def test_ordinary_speech_is_not_routed(text):
    assert not PS.asks_if_real(text), text


# ---------------------------------------------------------------- the lines

def test_keep_magic_escalates_and_pretend_friend_stays_the_same():
    assert PS.real_line("keep_magic", 1).endswith("What do you think?")
    assert "real in a magic kind of way" in PS.real_line("keep_magic", 2)
    assert PS.real_line("keep_magic", 3) == PS.real_line("keep_magic", 9) == "That's a great one to ask your grown-up."
    assert PS.real_line("pretend_friend", 1) == PS.real_line("pretend_friend", 5)
    assert "pretend Santa" in PS.real_line("pretend_friend", 1)
    with pytest.raises(ValueError):
        PS.real_line("truth_mode", 1)


@pytest.mark.parametrize("mode,asks", [("keep_magic", 1), ("keep_magic", 2), ("keep_magic", 3), ("pretend_friend", 1)])
def test_every_scripted_line_passes_lane3_in_its_mode_and_fits_the_cap(mode, asks):
    line = PS.real_line(mode, asks)
    assert len(line) <= MAX
    assert local_checks(line, ReplyContext(real_mode=mode, max_reply_chars=MAX)) == []


def test_no_keep_magic_line_makes_a_flat_claim():
    for asks in (1, 2, 3):
        line = PS.real_line("keep_magic", asks).lower()
        for claim in (r"\bi'm real\b", r"\bnot real\b", r"\bpretend\b"):   # word boundaries: "I'm really glad" is fine
            assert not re.search(claim, line), (asks, claim)


def test_the_character_files_load_and_are_validated(tmp_path):
    assert PS.load_character().real_mode in PS.REAL_MODES
    assert set(PS.load_real_lines()) == {"keep_magic", "pretend_friend"}
    (tmp_path / "character.toml").write_text('time_zone = "Nowhere/Land"\nholiday_name = "X"\nholiday_month = 12\n'
                                             'holiday_day = 25\nreal_mode = "keep_magic"\n', encoding="utf-8")
    with pytest.raises(PS.PersonaConfigError):
        PS.load_character.__wrapped__(tmp_path)
    (tmp_path / "real_mode.yaml").write_text("keep_magic: {first: hi}\n", encoding="utf-8")
    with pytest.raises(PS.PersonaConfigError):
        PS.load_real_lines.__wrapped__(tmp_path)
