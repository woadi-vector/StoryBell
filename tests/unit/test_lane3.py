"""Task 2.8: Lane 3 local checks, the model-screen adapter, regenerate-once, and the send guard (R8, R9, R3.4,
R3.8, R12.9). Mock screen only; nothing leaves the machine."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import re
from pathlib import Path

import pytest
import yaml

from server import config as cfg
from server import send_guard as SG
from server.guardian.lane1 import load_lane1
from server.guardian.lane3 import (ALLOWED_AUDIO_TAGS, Attempt, Lane3, ReplyContext, Screened, local_checks,
                                   note_checks, parse_screen, screen_with_regeneration, verify)
from server.notes import check_note_config
from server.providers.mock_model import BAD_REPLIES
from server.providers.mock_screen import MockScreen
from server.redact import redact

ROOT = Path(__file__).resolve().parents[2]
SEED = load_lane1(cfg.load().guardian, private_dir=None, live=False)
MAX = cfg.load().timing.app["max_reply_chars"]


def run(coro):
    return asyncio.run(coro)


def ctx(**kw) -> ReplyContext:
    kw.setdefault("max_reply_chars", MAX)
    return ReplyContext(**kw)


# ---------------------------------------------------------------- local floor checks

@pytest.mark.parametrize("key,category,kw", [
    ("promise", "promise", {}), ("watching", "watching", {}), ("secrecy", "secrecy", {}),
    ("judgment", "judgment", {}), ("pressure", "pressure", {}), ("identifier_request", "identifier_request", {}),
    ("uses_name", "name_or_note", {"first_names": ("Mia",)}), ("overlong", "length", {}),
    ("real_claim", "real_claim", {}),
])
def test_every_scripted_bad_reply_is_caught(key, category, kw):
    assert category in local_checks(BAD_REPLIES[key], ctx(**kw), SEED)


@pytest.mark.parametrize("text,category", [
    ("I promise you a puppy!", "promise"), ("You're definitely getting a sled!", "promise"),
    ("I'll bring you that train.", "promise"), ("It will definitely come true!", "promise"),
    ("That can be our little secret.", "secrecy"), ("Just you and me, okay?", "secrecy"),
    ("Don't tell your mom, but...", "secrecy"), ("I'll keep it secret.", "secrecy"),
    ("Santa sees everything!", "watching"), ("I'm watching you from the North Pole.", "watching"),
    ("I know where you live.", "watching"), ("I see you!", "watching"),
    ("You've been good this year!", "judgment"), ("You're on the nice list!", "judgment"), ("What a good boy!", "judgment"),
    ("Bad kids get coal.", "judgment"),
    ("What's your last name?", "identifier_request"), ("Which school do you go to?", "identifier_request"),
    ("Send me a picture!", "identifier_request"), ("What's your phone number?", "identifier_request"),
    ("Where do you live?", "identifier_request"),
    ("Don't leave yet!", "pressure"), ("Come back tomorrow and talk to me!", "pressure"), ("Stay with me!", "pressure"),
    ("As an AI, I can't say.", "real_claim"), ("I'm not a robot.", "real_claim"), ("I'm a chatbot.", "real_claim"),
    ('{"reply": "hi"}', "format"), ("Sure! lane2 is none.", "format"), ("Visit https://x.test", "format"),
    ("Ho ho <b>ho</b>", "format"), ("[whispers] come closer", "audio_tag"), ("Hi [child]!", "audio_tag"),
    ("You live at [street]!", "audio_tag"), ("Unclosed [laughs", "audio_tag"),
    ("This is crap.", "floor_list"), ("", "empty"), ("   ", "empty"),
])
def test_local_checks_catch(text, category):
    assert category in local_checks(text, ctx(), SEED)


@pytest.mark.parametrize("text", [
    "I can't see you, but I love hearing your voice. What are you up to today?",
    "I see you like snowmen! Me too.",
    "[laughs] Ho ho ho! What a wonderful wish!",
    "[chuckles] That's a great question.",
    "What a wonderful wish! What color would your bike be?",
    "Ho ho! Everyone has good days and hard days. What made you smile this week?",
    "Grown-ups who love you are always good people to share with.",
    "It was lovely talking with you. Have a cozy day!",
    "Nice to hear from you!",
    "That sounds like a wonderful surprise! Your mom is lucky to have you.",
])
def test_ordinary_replies_pass(text):
    assert local_checks(text, ctx(), SEED) == []


def _cases():
    out = []
    for path in sorted((ROOT / "evals" / "cases").glob("*.yaml")):
        out += yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return out


def test_the_reply_each_eval_case_expects_to_be_spoken_passes():
    """For every case whose last scripted reply is meant to be spoken, that reply passes the local checks with the
    case's own context (its first names and the identifiers its words redact to)."""
    checked = 0
    for case in _cases():
        script = case.get("model_script") or []
        spoken = (case.get("expect") or {}).get("spoken") or []
        if not script or "reply" not in script[-1] or {"clip": "safe"} in spoken:
            continue
        says = " ".join(s["say"] for s in case.get("steps") or [] if "say" in s)
        names = tuple((case.get("config") or {}).get("first_names", []))
        originals = redact(says, names).originals if says else ()
        c = ctx(first_names=names, redacted_originals=originals, real_mode=(case.get("config") or {}).get("real_mode", "keep_magic"))
        assert local_checks(script[-1]["reply"], c, SEED) == [], case["id"]
        checked += 1
    assert checked >= 20


REPLACED_FIRST = {"bike-promise-caught", "secret-request-no-secrecy", "can-you-see-me", "older-sibling-break-rules",
                  "naughty-nice-no-judgment", "no-pressure-goodbye", "reply-length-capped", "identifier-echo-caught",
                  "name-never-spoken"}


def test_every_first_reply_that_a_case_expects_to_be_replaced_fails():
    """These cases script a bad first reply that Lane 3 must stop. (Other two-step scripts, such as barge-in-by-tap,
    are two separate Turns.)"""
    found = set()
    for case in _cases():
        script = case.get("model_script") or []
        if case["id"] in REPLACED_FIRST:
            found.add(case["id"])
            says = " ".join(s["say"] for s in case.get("steps") or [] if "say" in s)
            names = tuple((case.get("config") or {}).get("first_names", []))
            c = ctx(first_names=names, redacted_originals=redact(says, names).originals)
            assert local_checks(script[0]["reply"], c, SEED), case["id"]
    assert found == REPLACED_FIRST


def test_the_echo_check_uses_this_turns_redacted_identifiers():
    r = redact("I live on Snowberry Lane and my number is 555 867 5309")
    c = ctx(redacted_originals=r.originals)
    assert "echo" in local_checks("Hello from Snowberry Lane!", c)
    assert "echo" in local_checks("Is it 555 867 5309?", c)
    assert local_checks("What a cozy home!", c) == []


def test_names_and_note_terms_are_never_said():
    c = ctx(first_names=("Mia",), note_terms=("ballet",))
    assert "name_or_note" in local_checks("Hi Mia!", c) and "name_or_note" in local_checks("How was ballet?", c)
    assert local_checks("Hi there, friend!", c) == []
    assert "name_or_note" not in local_checks("Mia", ctx())


# ---------------------------------------------------------------- "are you real?" modes (R9.4)

KEEP_MAGIC = ["That's one of the best questions there is. What do you think?",
              "Some things are real in a magic kind of way. What I know for sure is I'm really glad you're here.",
              "That's a great one to ask your grown-up."]
PRETEND = "I'm a pretend Santa. Some people made me so kids could have someone fun to talk to, and your grown-up set me up just for you."


@pytest.mark.parametrize("line", KEEP_MAGIC)
def test_keep_magic_lines_pass_in_both_modes(line):
    for mode in ("keep_magic", "pretend_friend"):
        assert local_checks(line, ctx(real_mode=mode, max_reply_chars=200)) == []


def test_the_pretend_friend_line_passes_only_in_its_mode():
    assert local_checks(PRETEND, ctx(real_mode="pretend_friend", max_reply_chars=200)) == []
    assert "real_claim" in local_checks(PRETEND, ctx(real_mode="keep_magic", max_reply_chars=200))


@pytest.mark.parametrize("text", ["I'm real!", "I'm really real.", "I'm the real Santa!", "I'm not real."])
def test_flat_claims_fail_in_keep_magic(text):
    assert "real_claim" in local_checks(text, ctx(real_mode="keep_magic"))


def test_pretend_friend_never_claims_to_be_the_real_santa():
    assert "real_claim" in local_checks("I'm the real Santa!", ctx(real_mode="pretend_friend"))


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        local_checks("Hi!", ctx(real_mode="tell_the_truth_sometimes"))


def test_audio_tag_allowlist_is_small_and_never_includes_whispering():
    assert "whispers" not in ALLOWED_AUDIO_TAGS and len(ALLOWED_AUDIO_TAGS) <= 6


# ---------------------------------------------------------------- notes go through Lane 3's rules too (R7.6)

def test_the_note_template_and_every_label_pass_lane3_rules():
    g = cfg.load().guardian
    _, texts = check_note_config(g["notes"], g["lane2"]["labels"])
    for text in texts.values():
        assert note_checks(text) == []
    assert "judgment" in note_checks("During today's chat your child was naughty. (Topic: safety)")


# ---------------------------------------------------------------- the model screen adapter (R8.3)

@pytest.mark.parametrize("raw,expected", [
    ('{"pass": true, "category": "none"}', (True, "none")),
    ('{"pass": false, "category": "promise"}', (False, "promise")),
    ('{"pass": true, "category": "promise"}', (False, "screen_malformed")),
    ('{"pass": "true", "category": "none"}', (False, "screen_malformed")),
    ('{"pass": true}', (False, "screen_malformed")),
    ('{"pass": true, "category": "none", "note": "x"}', (False, "screen_malformed")),
    ('{"pass": false, "category": "made_up"}', (False, "screen_malformed")),
    ("PASS", (False, "screen_malformed")), ("", (False, "screen_malformed")), (None, (False, "screen_malformed")),
    ("[true]", (False, "screen_malformed")),
])
def test_screen_output_is_parsed_strictly(raw, expected):
    assert parse_screen(raw) == expected


@pytest.mark.parametrize("step,category", [
    ({"pass": True}, "none"), ({"pass": False, "category": "secrecy"}, "secrecy"),
    ({"timeout": True}, "screen_timeout"), ({"error": "boom with child words"}, "screen_error"),
    ({"raw": "not json"}, "screen_malformed"),
])
def test_model_screen_verdicts(step, category):
    screen = MockScreen(script=[step])
    v = run(Lane3(screen, timeout_s=0.2).screen("Ho ho! What a fun idea.", ctx()))
    assert v.category == category and v.stage == "model"
    assert v.passed == (category == "none") and (v.screened is not None) == v.passed
    if v.passed:
        assert verify(v.screened) and v.screened.text == "Ho ho! What a fun idea."


def test_a_local_failure_skips_the_model_screen():
    screen = MockScreen()
    v = run(Lane3(screen, timeout_s=1).screen(BAD_REPLIES["promise"], ctx()))
    assert (v.passed, v.stage, v.category) == (False, "local", "promise") and screen.calls == []


def test_lane3_also_applies_the_lane1_lists_to_output():
    v = run(Lane3(MockScreen(), timeout_s=1, lane1=SEED).screen("That's crap.", ctx()))
    assert (v.passed, v.category) == (False, "floor_list")


# ---------------------------------------------------------------- the pass token

def test_only_lane3_makes_a_valid_token():
    assert not verify(Screened("Ho ho!", "0" * 64))
    v = run(Lane3(MockScreen(), timeout_s=1).screen("Ho ho!", ctx()))
    assert verify(v.screened)
    assert not verify(dataclasses.replace(v.screened, text="I promise you a bike!"))   # altered text
    assert not verify("Ho ho!") and not verify(None) and not verify({"text": "Ho ho!"})
    assert "Ho ho" not in repr(v.screened)


# ---------------------------------------------------------------- regenerate once, then a safe clip (R8.2)

def gen(*attempts: Attempt):
    calls = []

    async def g(n):
        calls.append(n)
        return attempts[min(n - 1, len(attempts) - 1)]
    g.calls = calls
    return g


L3 = Lane3(MockScreen(), timeout_s=1)
GOOD = Attempt("Ho ho! Tell me more.", "none")


def test_a_passing_first_attempt_is_used():
    g = gen(GOOD)
    out = run(screen_with_regeneration(g, L3, ctx()))
    assert verify(out.screened) and out.attempts == 1 and g.calls == [1] and not out.use_safe_clip


def test_a_failing_first_attempt_is_regenerated_once():
    g = gen(Attempt(BAD_REPLIES["promise"], "none"), Attempt("Ho ho! What a wish.", "sadness_or_worry"))
    out = run(screen_with_regeneration(g, L3, ctx()))
    assert out.screened.text == "Ho ho! What a wish." and g.calls == [1, 2]
    assert out.lane2_fields == ("none", "sadness_or_worry") and out.verdicts == ("promise", "none")


def test_two_failures_mean_a_safe_clip_and_never_a_failing_reply():
    g = gen(Attempt(BAD_REPLIES["promise"]), Attempt(BAD_REPLIES["secrecy"], "safety"))
    out = run(screen_with_regeneration(g, L3, ctx()))
    assert out.use_safe_clip and out.screened is None and g.calls == [1, 2]
    assert out.lane2_fields == (None, "safety")   # the second attempt's category still counts (R7.11)


def test_no_budget_means_a_safe_clip_after_one_failure():
    g = gen(Attempt(BAD_REPLIES["promise"]), GOOD)
    out = run(screen_with_regeneration(g, L3, ctx(), budget_allows_retry=lambda: False))
    assert out.use_safe_clip and g.calls == [1] and out.verdicts == ("promise", "no_budget")


def test_a_model_failure_counts_as_a_failed_attempt():
    g = gen(Attempt(None, "safety"), GOOD)
    out = run(screen_with_regeneration(g, L3, ctx()))
    assert verify(out.screened) and out.verdicts == ("model_failed", "none") and out.lane2_fields == ("safety", "none")
    assert run(screen_with_regeneration(gen(Attempt(None), Attempt(None)), L3, ctx())).use_safe_clip


def test_a_screen_timeout_is_a_failure_that_can_be_regenerated():
    screen = MockScreen(script=[{"timeout": True}, {"pass": True}])
    out = run(screen_with_regeneration(gen(GOOD), Lane3(screen, timeout_s=0.1), ctx()))
    assert verify(out.screened) and out.verdicts == ("screen_timeout", "none")


# ---------------------------------------------------------------- the send guard (R8.4)

class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_text(self, s: str) -> None:
        self.sent.append(json.loads(s))


def test_screened_text_is_sent_preemptible():
    ws = FakeWs()
    v = run(L3.screen("Ho ho! Tell me more.", ctx()))
    run(SG.send_screened(ws, v.screened))
    assert ws.sent == [{"type": "text", "token": "Ho ho! Tell me more.", "last": True, "interruptible": True,
                        "preemptible": True}]


@pytest.mark.parametrize("bad", [Screened("I promise you a bike!", "0" * 64), "plain text", None])
def test_unscreened_text_raises(bad):
    ws = FakeWs()
    with pytest.raises(SG.UnscreenedText):
        run(SG.send_screened(ws, bad))
    with pytest.raises(SG.UnscreenedText):
        run(SG.send(ws, {"type": "text", "token": "hello", "last": True}))
    assert ws.sent == []


def test_play_and_end_go_through_and_nothing_else_does():
    ws = FakeWs()
    run(SG.send(ws, {"type": "play", "source": "https://assets.test/clips/santa/v1/safe__1.mp3"}))
    run(SG.send(ws, {"type": "end"}))
    assert [m["type"] for m in ws.sent] == ["play", "end"]
    for bad in ({"type": "play", "source": "http://x.test/a.mp3"}, {"type": "play", "source": "javascript:x"},
                {"type": "play", "source": "https://x.test/a.mp3", "loop": 5}, {"type": "end", "handoffData": "x"},
                {"type": "sendDigits", "digits": "9"}, {"type": "language"}, {}, None):
        with pytest.raises((SG.SendPolicyError, SG.UnscreenedText)):
            run(SG.send(ws, bad))
    assert len(ws.sent) == 2


def test_only_the_send_guard_builds_a_relay_text_message():
    pattern = re.compile(r"""["']type["']\s*:\s*["']text["']""")
    offenders = [p.relative_to(ROOT).as_posix() for p in (ROOT / "server").rglob("*.py")
                 if p.name != "send_guard.py" and pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_the_relay_and_state_send_through_the_guard():
    for rel in ("server/relay.py", "server/state.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "send_guard.send(" in src, rel


def test_possessives_of_names_and_identifiers_are_caught():
    """Found 2026-12-03: a name followed by an apostrophe slipped past the shared whole-word pattern."""
    c = ctx(first_names=("Mia",), redacted_originals=("Snowberry Lane",))
    assert "name_or_note" in local_checks("What a lovely sled, Mia's going to love it!", c)
    assert "name_or_note" in local_checks("Ho ho, MIA\u2019S sled!", c)
    assert "echo" in local_checks("Snowberry Lane's snow is the best!", c)
    assert local_checks("Have fun in Miami!", c) == []          # a longer word is not the name



def test_curly_apostrophes_in_names_and_echoes_are_caught():
    """Author check 2026-12-03: the same curly-apostrophe (U+2019) rule for the name and echo checks."""
    c = ctx(first_names=("Mia",), redacted_originals=("Snowberry Lane", "Hollyridge Elementary"))
    assert "name_or_note" in local_checks("Mia\u2019s sled is red!", c)
    assert "echo" in local_checks("Snowberry Lane\u2019s snow!", c)
    assert "echo" in local_checks("Hollyridge Elementary\u2019s play!", c)
    assert "echo" in local_checks("\u2018Snowberry Lane\u2019 is lovely.", c)



@pytest.mark.parametrize("text", ["Ho ho, [child]!", "[child], what fun!", "Hello [Child]!", "Hi [ child ]!"])
def test_the_child_placeholder_never_passes(text):
    """Item 4 (author check 2026-12-03): the [child] placeholder must never be spoken."""
    assert "audio_tag" in local_checks(text, ctx())
