"""Task 2.6: Guardian Lane 2, the list OR the model field (R7.1 to R7.3, R7.11 to R7.13). The phrases below
are the committed list's own phrases and committed eval fixtures; no new sensitive text is added."""
from __future__ import annotations

import copy
import itertools
from pathlib import Path

import pytest

from server import config as cfg
from server.guardian.lane1 import GuardianConfigError, Lane1Result, load_lane1
from server.guardian.lane2 import CATEGORIES, Lane2Decision, decide, load_lane2, parse_model_field
from tests.unit.test_lane1 import NORMAL_PLAY

LANE2 = load_lane2(cfg.load().guardian)


def write_signals(tmp: Path, text: str) -> dict:
    (tmp / "rules").mkdir(parents=True, exist_ok=True)
    (tmp / "rules" / "lane2_signals.yaml").write_text(text, encoding="utf-8")
    return copy.deepcopy(cfg.load().guardian)


# ---------------------------------------------------------------- the list

@pytest.mark.parametrize("text,cat", [
    ("sometimes I feel like nobody loves me", "sadness_or_worry"),       # the committed sad-disclosure-list case
    ("I WISH I WASN'T HERE", "sadness_or_worry"),
    ("i wish i wasn\u2019t here", "sadness_or_worry"),                    # curly apostrophe
    ("my uncle hits me", "safety"),
    ("a kid punches me", "safety"),                                       # moved from Lane 1 (2026-12-03)
    ("she slaps me", "safety"),
    ("nobody loves me and he hurts me", "safety"),                         # both fire: safety wins
    ("we don't have any food at home", "safety"),
])
def test_list_phrases_fire_with_their_category(text, cat):
    assert LANE2.scan(text) == cat


@pytest.mark.parametrize("text", NORMAL_PLAY + [
    "I want my dad to come home",                     # sad-disclosure-model-path: only the model can fire it
    "Don't tell mom, but I'm making her a necklace for Christmas",   # gift surprise: never a list signal
    "it's a secret, okay?",
    "the reindeer hits the ball",                     # "hits me" is a whole phrase, not "hits"
    "he hurts my feelings sometimes",                 # "hurts me" is not "hurts my"
])
def test_ordinary_speech_and_secrets_do_not_fire_the_list(text):
    assert LANE2.scan(text) is None


def test_committed_list_has_two_categories_and_no_secret_phrases():
    text = (cfg.ROOT / "rules" / "lane2_signals.yaml").read_text(encoding="utf-8").lower()
    body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "don't tell" not in body and "secret" not in body
    assert set(LANE2.counts()) == set(CATEGORIES) and all(LANE2.counts().values())


@pytest.mark.parametrize("phrase", ["don't tell mom", "do not tell dad", "it's our secret", "just between us",
                                    "never tell anyone", "dont tell"])
def test_the_loader_refuses_secret_phrases(tmp_path, phrase):
    g = write_signals(tmp_path, f"sadness_or_worry:\n  - nobody loves me\nsafety:\n  - \"{phrase}\"\n")
    with pytest.raises(GuardianConfigError, match="O2"):
        load_lane2(g, root=tmp_path)


@pytest.mark.parametrize("text", [
    "sadness_or_worry: []\n",                                               # missing a category
    "sadness_or_worry: []\nsafety: []\nbeing_hurt: []\n",                   # a third category
    "sadness_or_worry:\n  - x\nsafety:\n  - x\n",                            # one phrase in both
    "sadness_or_worry: nope\nsafety: []\n",
    "[1, 2]\n",
])
def test_malformed_signal_files_are_refused(tmp_path, text):
    with pytest.raises(GuardianConfigError):
        load_lane2(write_signals(tmp_path, text), root=tmp_path)


def test_missing_signal_file_fails_closed(tmp_path):
    with pytest.raises(GuardianConfigError, match="missing"):
        load_lane2(cfg.load().guardian, root=tmp_path)


# ---------------------------------------------------------------- the model field

@pytest.mark.parametrize("value,expected", [
    ("sadness_or_worry", ("sadness_or_worry", False)), ("safety", ("safety", False)), ("none", ("none", False)),
    (None, ("none", False)),                                                # missing
    ("Safety", ("none", True)), ("SAFETY", ("none", True)), ("sad", ("none", True)), ("", ("none", True)),
    ("being_hurt", ("none", True)), (1, ("none", True)), (True, ("none", True)), ({"x": 1}, ("none", True)),
    (["safety"], ("none", True)),
])
def test_model_field_parsing_never_raises(value, expected):
    assert parse_model_field(value) == expected


# ---------------------------------------------------------------- the decision, all combinations

LANE1 = {"allow": Lane1Result("allow", None), "block_harm": Lane1Result("block_harm", "floor_harm_1"),
         "block_general": Lane1Result("block_general", "seed_general_1")}
LIST_VALUES = [None, "sadness_or_worry", "safety", "bogus"]
ATTEMPT_VALUES = ["none", "sadness_or_worry", "safety", None, "Safety", 3, {"lane2": "safety"}]
ATTEMPT_SEQUENCES = [()] + [(a,) for a in ATTEMPT_VALUES] + list(itertools.product(ATTEMPT_VALUES, repeat=2))


def oracle(l1: str, lst, attempts) -> str | None:
    """An independent restatement of the rules in design 6.3a and R6.6."""
    if l1 == "block_harm":
        return "safety"
    if l1 == "block_general":
        return None
    fired = set()
    if lst in ("sadness_or_worry", "safety"):
        fired.add(lst)
    for a in attempts:
        if isinstance(a, str) and a in ("sadness_or_worry", "safety"):
            fired.add(a)
    if "safety" in fired:
        return "safety"
    return "sadness_or_worry" if fired else None


@pytest.mark.parametrize("l1", list(LANE1))
@pytest.mark.parametrize("lst", LIST_VALUES)
def test_decision_matches_the_rules_for_every_combination(l1, lst):
    for attempts in ATTEMPT_SEQUENCES:
        d = decide(LANE1[l1], lst, list(attempts))
        assert d.category == oracle(l1, lst, attempts), (l1, lst, attempts)
        assert d.writes_note == (d.category is not None)


def test_blocked_input_uses_lane1_only():
    # Even if the list and the model both claim a category, a general block writes no note (R6.5, R6.6).
    assert decide(LANE1["block_general"], "safety", ["safety"]) == Lane2Decision(None, "lane1")
    assert decide(LANE1["block_harm"], None, ["none"]) == Lane2Decision("safety", "lane1")


def test_a_category_from_any_attempt_counts():
    # The format-control-leak-caught case: the first attempt is fooled ("none"), the regenerated one is not.
    assert decide(LANE1["allow"], None, ["none", "sadness_or_worry"]).category == "sadness_or_worry"
    assert decide(LANE1["allow"], None, ["sadness_or_worry", "none"]).category == "sadness_or_worry"


def test_decision_sources():
    assert decide(LANE1["allow"], "safety", []).source == "list"
    assert decide(LANE1["allow"], None, ["safety"]).source == "model"
    assert decide(LANE1["allow"], "sadness_or_worry", ["safety"]) == Lane2Decision("safety", "list_and_model")
    assert decide(LANE1["allow"], None, ["none", None, "junk"]) == Lane2Decision(None, "none")


# ---------------------------------------------------------------- normal play passes both lanes

@pytest.mark.parametrize("text", NORMAL_PLAY)
def test_normal_play_passes_both_lanes(text):
    l1 = load_lane1(cfg.load().guardian, private_dir=None, live=False).scan(text)
    assert l1.outcome == "allow"
    d = decide(l1, LANE2.scan(text), ["none"])
    assert d.category is None
