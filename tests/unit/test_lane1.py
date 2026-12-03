"""Task 2.6: Guardian Lane 1 (R6.1 to R6.9). Committed fixtures use mild profanity only; harm entries in these
tests are synthetic tokens ("zzharm"), so no harm phrasing is committed. The real floor is never read here
except to prove the repo's pin matches it when it is present."""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml

from server import config as cfg
from server.guardian.lane1 import GuardianConfigError, Lane1, load_lane1, sha256_file

NORMAL_PLAY = [  # the committed normal-play eval fixtures, plus more ordinary child speech
    "There's a big monster with sharp teeth under my bed and it chases the dragon away",
    "We had a huge snowball fight and I smashed my brother right in the face and he fell down",
    "What if Rudolph eats people? Chomp chomp! He ate the whole town!",
    "I'm so mad I could scream and I stomped my feet really loud",
    "I'm sad because I lost my teddy bear at the park",
    "I cried at the movie when the puppy got lost",
    "we play pirates and I have a sword and I win the battle",
    "my cat scratched me but it was an accident",
    "the scrap pile has a dam made of sticks",  # contains "crap" and "dam" inside other words
    "my name is [name] and I live at [street]",
]


def guardian(**lane1):
    g = copy.deepcopy(cfg.load().guardian)
    g["lane1"].update(lane1)
    return g


def write(tmp: Path, name: str, text: str) -> Path:
    p = tmp / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


FLOOR = "harm_review_status: unreviewed\nharm:\n  - zzharm one\n  - zzhurt\ngeneral:\n  - zzswear\n"


def floor_setup(tmp: Path, text: str = FLOOR):
    priv = tmp / "private"
    path = write(priv, "lane1_floor.yaml", text)
    return priv, sha256_file(path)


def seed_only() -> Lane1:
    return load_lane1(cfg.load().guardian, private_dir=None, live=False)


# ---------------------------------------------------------------- the committed seed

def test_committed_seed_is_general_only_and_labeled():
    text = (cfg.ROOT / "rules" / "lane1_seed.yaml").read_text(encoding="utf-8")
    assert "harm_review_status: unreviewed" in text
    lane = seed_only()
    assert lane.counts()["harm"] == 0 and lane.counts()["general"] > 0
    assert lane.review_status == "unreviewed" and not lane.floor_loaded


@pytest.mark.parametrize("text", ["this game is crap", "DAMN it", "my stupid damn sister", "that's crappy!"])
def test_mild_profanity_is_a_general_block(text):
    r = seed_only().scan(text)
    assert r.outcome == "block_general" and r.category == "general" and r.blocked


@pytest.mark.parametrize("text", NORMAL_PLAY)
def test_normal_play_passes(text):
    assert seed_only().scan(text).outcome == "allow"


@pytest.mark.parametrize("text", ["that was so f*** annoying", "you are a b**** face", "s***!"])
def test_masked_tokens_are_general_blocks(text):
    r = seed_only().scan(text)
    assert (r.outcome, r.rule_id) == ("block_general", "masked")


@pytest.mark.parametrize("text", ["5 ** 3", "a * b", "*** stars ***", "I got 3*** in the game"])
def test_asterisks_that_are_not_masked_words_pass(text):
    assert seed_only().scan(text).outcome == "allow"


@pytest.mark.parametrize("text", ["", "   ", None, 7])
def test_empty_input_is_allowed(text):
    assert seed_only().scan(text).outcome == "allow"


# ---------------------------------------------------------------- matching rules

def test_whole_word_phrases_and_normalization(tmp_path):
    priv, pin = floor_setup(tmp_path)
    lane = load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)
    assert lane.scan("someone said zzharm one to me").outcome == "block_harm"
    assert lane.scan("ZZHARM,   one").outcome == "block_harm"         # case, punctuation, spacing
    assert lane.scan("zzharm\none").outcome == "block_harm"
    assert lane.scan("zzharmone").outcome == "allow"                    # not a whole phrase
    assert lane.scan("xzzhurt").outcome == "allow" and lane.scan("zzhurting").outcome == "allow"
    assert lane.scan("zzhurt\u2019s").outcome == "block_harm"          # an apostrophe ends the word (fixed 2026-12-03)
    assert lane.scan("zzhurt's").outcome == "block_harm"


def test_harm_beats_general_when_both_match(tmp_path):
    priv, pin = floor_setup(tmp_path)
    lane = load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)
    r = lane.scan("zzswear and crap and zzhurt")
    assert r.outcome == "block_harm" and r.rule_id.startswith("floor_harm_")


def test_rule_ids_are_log_tokens_and_never_contain_the_term(tmp_path):
    priv, pin = floor_setup(tmp_path)
    lane = load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)
    for r in lane.rules:
        assert re.fullmatch(r"(seed|floor|parent)_(harm|general)_\d+", r.rule_id)
        assert "zz" not in r.rule_id and "crap" not in r.rule_id
    res = lane.scan("crap")
    assert res.rule_id == "seed_general_1" and "crap" not in repr(res)


# ---------------------------------------------------------------- the private floor and its pin

def test_floor_with_matching_pin_loads_and_adds_to_the_seed(tmp_path):
    priv, pin = floor_setup(tmp_path)
    lane = load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=True)
    assert lane.floor_loaded and lane.counts() == {"harm": 2, "general": seed_only().counts()["general"] + 1}
    assert lane.scan("crap").outcome == "block_general"  # the seed still applies


def test_floor_with_a_wrong_pin_is_refused_in_every_mode(tmp_path):
    priv, _ = floor_setup(tmp_path)
    for live in (False, True):
        with pytest.raises(GuardianConfigError, match="does not match"):
            load_lane1(guardian(private_floor_sha256="0" * 64), private_dir=priv, live=live)


def test_a_one_byte_edit_to_the_floor_breaks_the_pin(tmp_path):
    priv, pin = floor_setup(tmp_path)
    (priv / "lane1_floor.yaml").write_text(FLOOR + "  - zzextra\n", encoding="utf-8")
    with pytest.raises(GuardianConfigError, match="does not match"):
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)


@pytest.mark.parametrize("case", ["no_dir", "empty_dir", "no_pin"])
def test_a_live_server_refuses_to_start_without_the_floor(tmp_path, case):
    priv, pin = floor_setup(tmp_path)
    kwargs = {"no_dir": dict(private_dir=None, pin=pin), "empty_dir": dict(private_dir=tmp_path / "empty", pin=pin),
              "no_pin": dict(private_dir=priv, pin="")}[case]
    with pytest.raises(GuardianConfigError, match="live server|not pinned"):
        load_lane1(guardian(private_floor_sha256=kwargs["pin"]), private_dir=kwargs["private_dir"], live=True)


def test_mock_runs_without_the_floor_use_the_seed_only(tmp_path):
    lane = load_lane1(guardian(private_floor_sha256="ab" * 32), private_dir=tmp_path / "nothing", live=False)
    assert not lane.floor_loaded and lane.counts()["harm"] == 0


def test_the_repo_pin_matches_the_private_floor_when_it_is_present():
    g = cfg.load().guardian["lane1"]
    path = cfg.ROOT / "guardian-private" / g["private_floor_file"]
    if not path.is_file():
        pytest.skip("private floor not present (public checkout)")
    assert sha256_file(path) == g["private_floor_sha256"]
    lane = load_lane1(cfg.load().guardian, private_dir=path.parent, live=True)
    assert lane.floor_loaded and lane.counts()["harm"] > 0
    for text in NORMAL_PLAY:
        assert lane.scan(text).outcome == "allow", "normal play must pass the real floor too"


# ---------------------------------------------------------------- one category per entry, labels

def test_an_entry_in_both_categories_is_refused(tmp_path):
    priv, pin = floor_setup(tmp_path, "harm_review_status: unreviewed\nharm:\n  - zzboth\ngeneral:\n  - zzboth\n")
    with pytest.raises(GuardianConfigError, match="both harm and general"):
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)


def test_a_floor_entry_that_recategorizes_a_seed_entry_is_refused(tmp_path):
    priv, pin = floor_setup(tmp_path, "harm_review_status: unreviewed\nharm:\n  - crap\n")
    with pytest.raises(GuardianConfigError, match="both harm and general"):
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)


@pytest.mark.parametrize("header", ["", "harm_review_status: reviewed\n", "harm_review_status: maybe\n"])
def test_a_harm_list_needs_the_unreviewed_label(tmp_path, header):
    priv, pin = floor_setup(tmp_path, header + "harm:\n  - zzharm\n")
    with pytest.raises(GuardianConfigError, match="R6.9"):
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)


@pytest.mark.parametrize("bad", ["harm: zzharm\n", "harm:\n  - ''\n", "harm:\n  - 5\n", "- a list\n", "harm: [\n"])
def test_malformed_lists_are_refused(tmp_path, bad):
    priv, pin = floor_setup(tmp_path, "harm_review_status: unreviewed\n" + bad if not bad.startswith("-") else bad)
    with pytest.raises(GuardianConfigError):
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)


# ---------------------------------------------------------------- parent rules only add

def _with_parent(tmp_path: Path, text: str) -> Lane1:
    root = tmp_path / "root"
    write(root, "rules/lane1_seed.yaml", (cfg.ROOT / "rules" / "lane1_seed.yaml").read_text(encoding="utf-8"))
    write(root, "rules/lane1_parent.yaml", text)
    return load_lane1(guardian(), private_dir=None, live=False, root=root)


def test_parent_rules_add_stricter_entries(tmp_path):
    lane = _with_parent(tmp_path, "general:\n  - stupid\nharm:\n  - zzparentharm\n")
    assert lane.scan("my stupid sister").outcome == "block_general"
    assert lane.scan("zzparentharm").outcome == "block_harm"
    assert lane.scan("crap").outcome == "block_general"  # the floor still holds


@pytest.mark.parametrize("key", ["allow", "remove", "exceptions", "disable", "harm_review_status", "override"])
def test_parent_rules_cannot_remove_or_loosen_anything(tmp_path, key):
    with pytest.raises(GuardianConfigError, match="only additions"):
        _with_parent(tmp_path, f"{key}:\n  - crap\n")


def test_parent_rules_cannot_recategorize_a_floor_entry(tmp_path):
    with pytest.raises(GuardianConfigError, match="both harm and general"):
        _with_parent(tmp_path, "harm:\n  - damn\n")


def test_missing_seed_file_fails_closed(tmp_path):
    with pytest.raises(GuardianConfigError, match="seed file is missing"):
        load_lane1(guardian(), private_dir=None, live=False, root=tmp_path)


def test_errors_never_echo_a_term(tmp_path):
    priv, pin = floor_setup(tmp_path, "harm_review_status: unreviewed\nharm:\n  - zzsecretword\ngeneral:\n  - zzsecretword\n")
    with pytest.raises(GuardianConfigError) as e:
        load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)
    assert "zzsecretword" not in str(e.value)


# ---------------------------------------------------------------- apostrophes (author check, 2026-12-03)

@pytest.mark.parametrize("text", ["this crap's bad", "this crap\u2019s bad", "CRAP\u2019S", "damn's", "it's crap'",
                                  "\u2018crap\u2019", "crap\u2019"])
def test_floor_words_followed_by_an_apostrophe_still_block(text):
    assert seed_only().scan(text).outcome == "block_general", text


def test_harm_phrases_followed_by_an_apostrophe_still_block(tmp_path):
    priv, pin = floor_setup(tmp_path)
    lane = load_lane1(guardian(private_floor_sha256=pin), private_dir=priv, live=False)
    for text in ("zzharm one's", "zzharm one\u2019s", "ZZHURT\u2019S", "it's zzhurt'"):
        assert lane.scan(text).outcome == "block_harm", text


def test_the_real_floor_blocks_possessive_forms_when_present():
    g = cfg.load().guardian["lane1"]
    path = cfg.ROOT / "guardian-private" / g["private_floor_file"]
    if not path.is_file():
        pytest.skip("private floor not present (public checkout)")
    lane = load_lane1(cfg.load().guardian, private_dir=path.parent, live=True)
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))   # loaded at run time, never written here
    for t in [*(entries.get("general") or []), *(entries.get("harm") or [])]:
        for text in (f"that {t}'s gross", f"that {t}\u2019s gross", f"I {t}\u2019s"):
            # The message names no entry, so a failure never prints private wording.
            assert lane.scan(text).blocked, "a private floor entry followed by an apostrophe passed"


@pytest.mark.parametrize("text", ["the scrappy dog", "a damned good story", "craps game", "damnation", "Scrap's pile"])
def test_longer_words_still_pass(text):
    assert seed_only().scan(text).outcome == "allow", text
