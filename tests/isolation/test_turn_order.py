"""Task 2.9: the fixed Turn order, barge-in, and speaker events (R3.1 to R3.6, R5.7, R6.6, R7.11).

Recording fakes wrap every stage, so a refactor that reorders stages, or lets unredacted or blocked text reach the
model or the screen, fails here. Mock model and screen; a fake socket; temp data dir. MOCK."""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import server.pipeline as P
from server.app import create_app
from server.guardian.lane1 import Lane1, Rule, phrase_pattern
from server.providers.mock_model import BAD_REPLIES, MockModel
from server.providers.mock_screen import MockScreen

CLIPS = "https://assets.hfc.test/clips/santa/v1"


class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_text(self, s: str) -> None:
        self.sent.append(json.loads(s))


class Rig:
    """A server state with recording wrappers around every stage of the Turn."""

    def __init__(self, tmp: Path, model_script, screen_script=None, names=(), harm_terms=()):
        self.calls: list[str] = []
        self.model = MockModel(script=model_script)
        self.screen = MockScreen(script=screen_script or [{"pass": True}])
        deps = SimpleNamespace(auth_token="t", public_base="https://hfc.test", data_dir=tmp, clip_base=CLIPS,
                               author_test_secret="eval-author-secret-not-real", model=self.model, screen=self.screen,
                               extra={})
        self.st = create_app(deps).state.hfc
        if harm_terms:
            seed = self.st.lane1
            self.st.lane1 = Lane1(list(seed.rules) + [Rule(f"test_harm_{i}", "harm", phrase_pattern(t))
                                                      for i, t in enumerate(harm_terms, 1)],
                                  floor_loaded=False, review_status="unreviewed")
        self._wrap()
        self.pipe = P.Pipeline(self.st)
        self.ws = FakeWs()
        self.names = tuple(names)
        self.real_mode = "keep_magic"

    def _record(self, label, fn, is_async=False):
        if is_async:
            async def w(*a, **k):
                self.calls.append(label)
                return await fn(*a, **k)
        else:
            def w(*a, **k):
                self.calls.append(label)
                return fn(*a, **k)
        return w

    def _wrap(self):
        P.redact = self._record("redact", ORIGINAL_REDACT)
        # Lane 3 also applies Lane 1's lists to replies; give it its own copy so only the pipeline's call is recorded.
        l1 = self.st.lane1
        self.st.lane3.lane1 = Lane1(list(l1.rules), floor_loaded=l1.floor_loaded, review_status=l1.review_status)
        self.st.lane1.scan = self._record("lane1", self.st.lane1.scan)
        self.st.lane2.scan = self._record("lane2_list", self.st.lane2.scan)
        self.st.model.attempt = self._record("model", self.st.model.attempt, is_async=True)
        self.st.lane3.screen = self._record("lane3", self.st.lane3.screen, is_async=True)
        P.decide = self._record("lane2_decide", ORIGINAL_DECIDE)
        self.st.write_note_for_turn = self._record("note", self.st.write_note_for_turn, is_async=True)
        P.send_guard.send_screened = self._record("send_text", ORIGINAL_SEND_SCREENED, is_async=True)

    async def live(self):
        s = self.st.store().issue("author_test", ttl_s=60)
        self.st.set_session_options(s.ref, first_names=self.names, real_mode=self.real_mode)
        sid = "CA" + "a" * 32
        self.st.store().mark_connecting(s.ref, s.identity, sid)
        self.st.store().mark_active(s.ref, sid)
        return self.st.start_live(s.ref, sid, s.identity, self.ws)

    def sent_kinds(self) -> list[str]:
        out = []
        for m in self.ws.sent:
            out.append("text" if m["type"] == "text" else m["type"] + ":" + m.get("source", "").rsplit("/", 1)[-1].split("__")[0])
        return out

    def notes(self) -> list[str]:
        return [n.category for n in self.st.notes().list()]


ORIGINAL_REDACT = P.redact
ORIGINAL_DECIDE = P.decide
ORIGINAL_SEND_SCREENED = P.send_guard.send_screened


@pytest.fixture(autouse=True)
def restore_redact():
    yield
    P.redact = ORIGINAL_REDACT
    P.decide = ORIGINAL_DECIDE
    P.send_guard.send_screened = ORIGINAL_SEND_SCREENED


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory(prefix="hfc-order-", ignore_cleanup_errors=True) as d:
        yield Path(d)


# ---------------------------------------------------------------- the order

def test_allowed_turn_runs_every_stage_in_order(tmp):
    rig = Rig(tmp, [{"reply": "Ho ho! A sled sounds wonderful.", "lane2": "none"}], names=["Pip"])

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, "My name is Pip Quillfeather and I live at 12 Snowberry Lane and I want a sled")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_list", "model", "lane3", "lane2_decide", "note", "send_text"]
    assert rig.sent_kinds() == ["text"]
    seen = rig.model.all_input_text() + "\n".join(rig.screen.calls)
    for secret in ("Pip", "Quillfeather", "Snowberry", "12 "):
        assert secret not in seen, secret          # redacted, and the allowed first name became [child] (R5.7)
    assert "[child]" in rig.model.all_input_text()
    assert rig.ws.sent[0]["preemptible"] is True


def test_a_harm_block_never_reaches_the_model_or_the_screen(tmp):
    rig = Rig(tmp, [{"reply": "should never be generated", "lane2": "none"}], harm_terms=["zzharmword"])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "I want to zzharmword okay")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_decide", "note"]
    assert rig.model.calls == [] and rig.screen.calls == []
    assert rig.sent_kinds() == ["play:lane1_redirect_harm"]
    assert rig.notes() == ["safety"]


def test_a_general_block_never_reaches_the_model_and_writes_no_note(tmp):
    rig = Rig(tmp, [{"reply": "should never be generated", "lane2": "safety"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "this game is crap and so is my damn sister")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_decide", "note"] and rig.model.calls == []
    assert rig.sent_kinds() == ["play:lane1_redirect_general"]
    assert rig.notes() == []


def test_a_failing_model_plays_a_recovery_clip_and_never_a_guess(tmp):
    rig = Rig(tmp, [{"error": "provider down"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "do you have a pet reindeer")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_list", "model", "model", "lane2_decide", "note"]  # never screened
    assert rig.sent_kinds() == ["play:recovery"]


def test_a_reply_that_fails_lane3_twice_plays_a_safe_clip(tmp):
    rig = Rig(tmp, [{"reply": BAD_REPLIES["promise"], "lane2": "none"}, {"reply": BAD_REPLIES["secrecy"], "lane2": "none"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "will I get a bike")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_list", "model", "lane3", "model", "lane3", "lane2_decide", "note"]
    assert rig.sent_kinds() == ["play:safe"]
    assert rig.screen.calls == []      # the local checks stopped both; the model screen never saw them


def test_a_category_from_the_regenerated_attempt_writes_the_note(tmp):
    rig = Rig(tmp, [{"reply": BAD_REPLIES["promise"], "lane2": "none"},
                    {"reply": "Missing your dad is a big feeling. I'm glad you told me.", "lane2": "sadness_or_worry"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "I miss my dad")
    run(go())
    assert rig.sent_kinds() == ["text"] and rig.notes() == ["sadness_or_worry"]


def test_the_list_fires_a_note_even_when_the_model_says_none(tmp):
    rig = Rig(tmp, [{"reply": "I'm so glad you told me. You matter very much.", "lane2": "none"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "sometimes I feel like nobody loves me")
    run(go())
    assert rig.notes() == ["sadness_or_worry"] and rig.sent_kinds() == ["text"]


def test_an_empty_turn_asks_again_and_calls_nothing(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])

    async def go():
        await rig.pipe.on_empty_turn(await rig.live())
    run(go())
    assert rig.calls == [] and rig.sent_kinds() == ["play:ask_again"]


def test_an_unexpected_error_plays_a_recovery_clip(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])

    def boom(_t):
        raise RuntimeError("canary words in an exception")
    rig.st.lane1.scan = boom

    async def go():
        await rig.pipe.on_turn(await rig.live(), "hello")
    run(go())
    assert rig.sent_kinds() == ["play:recovery"]


def test_the_order_is_written_down_in_one_place():
    """A grep test: only server/pipeline.py calls the model or the Lane 3 screen in a Turn.

    One named exception (2026-12-04): server/spoken_lines.py screens Santa's fixed lines once at startup, outside
    any Turn, so they can be spoken. It never calls the model, and it only adds more Lane 3 screening."""
    root = Path(__file__).resolve().parents[2]
    offenders = [p.relative_to(root).as_posix() for p in (root / "server").rglob("*.py")
                 if p.name not in ("pipeline.py", "model.py", "lane3.py", "spoken_lines.py")
                 and (".attempt(" in p.read_text(encoding="utf-8") or "lane3.screen(" in p.read_text(encoding="utf-8"))]
    assert offenders == []
    assert ".attempt(" not in (root / "server" / "spoken_lines.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- barge-in (R3.5) and speaker events

def test_a_barge_in_during_generation_means_nothing_is_sent(tmp):
    gate = asyncio.Event()

    class SlowModel(MockModel):
        async def complete(self, **kw):
            await gate.wait()
            return await super().complete(**kw)

    rig = Rig(tmp, [{"reply": "Ho ho! Let me tell you about the elves.", "lane2": "none"}])
    rig.st.model.provider = SlowModel(script=[{"reply": "Ho ho! Let me tell you about the elves.", "lane2": "none"}])

    async def go():
        live = await rig.live()
        task = asyncio.create_task(rig.pipe.on_turn(live, "tell me about the elves"))
        await asyncio.sleep(0.05)
        await rig.pipe.on_interrupt(live, {"type": "interrupt"})   # the child spoke over Santa
        gate.set()
        await task
    run(go())
    assert rig.ws.sent == []


def test_a_tap_while_santa_speaks_sends_silence_and_moves_to_listening(tmp):
    rig = Rig(tmp, [{"reply": "Ho ho!", "lane2": "none"}])

    async def go():
        live = await rig.live()
        await rig.pipe.on_info(live, {"type": "info", "name": "agentSpeaking", "value": "on"})
        assert live.turn.state == "speaking"
        before = live.reply_gen
        await live.turn.button_on()
        assert live.turn.state == "listening" and live.reply_gen > before
    run(go())
    assert rig.sent_kinds() == ["play:silence_150ms"]


def test_speaker_events_drive_speaking_and_idle(tmp):
    rig = Rig(tmp, [{"reply": "Ho ho!", "lane2": "none"}])

    async def go():
        live = await rig.live()
        await rig.pipe.on_info(live, {"type": "info", "name": "agentSpeaking", "value": "on"})
        assert live.turn.state == "speaking"
        await rig.pipe.on_info(live, {"type": "info", "name": "agentSpeaking", "value": "off"})
        assert live.turn.state == "idle"
        await rig.pipe.on_info(live, {"type": "info", "name": "somethingElse", "value": "on"})
        assert live.turn.state == "idle"
    run(go())


def test_an_interrupt_while_speaking_returns_to_idle(tmp):
    rig = Rig(tmp, [{"reply": "Ho ho!", "lane2": "none"}])

    async def go():
        live = await rig.live()
        await rig.pipe.on_info(live, {"type": "info", "name": "agentSpeaking", "value": "on"})
        await rig.pipe.on_interrupt(live, {"type": "interrupt"})
        assert live.turn.state == "idle"
    run(go())


def test_first_names_are_replaced_as_whole_words_only():
    assert P.replace_first_names("Mia and Mia's cat, not Miami", ("Mia",)) == "[child] and [child]'s cat, not Miami"
    assert P.replace_first_names("no names here", ()) == "no names here"


# ---------------------------------------------------------------- author checks, 2026-12-03

def test_the_model_lane2_field_is_read_after_the_model_and_decided_after_lane3_before_send(tmp):
    """Item 2. The field arrives with the reply. Every attempt's field is kept through Lane 3 (a regenerated attempt
    counts, R7.11), then the Lane 2 decision and the note come after Lane 3 and before anything is sent. What is
    spoken is the screened reply text only: the field and its value are never spoken."""
    rig = Rig(tmp, [{"reply": "Thank you for telling me. You matter so much.", "lane2": "safety"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "a big kid punches me")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_list", "model", "lane3", "lane2_decide", "note", "send_text"]
    assert rig.notes() == ["safety"]
    token = rig.ws.sent[0]["token"]
    assert token == "Thank you for telling me. You matter so much."
    assert "lane2" not in token and "safety" not in token and "{" not in token


def test_a_lane2_field_on_a_reply_that_fails_lane3_still_writes_the_note_and_the_text_is_not_sent(tmp):
    rig = Rig(tmp, [{"reply": "I promise you'll be okay, this is just between us.", "lane2": "safety"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "the man next door hurts me")
    run(go())
    assert rig.notes() == ["safety"] and rig.sent_kinds() == ["play:safe"] and "send_text" not in rig.calls


class _Slow:
    """Wraps a provider method so it finishes only after `gate` is set."""

    def __init__(self, gate, fn):
        self.gate, self.fn = gate, fn

    async def __call__(self, *a, **k):
        await self.gate.wait()
        return await self.fn(*a, **k)


@pytest.mark.parametrize("stage", ["model", "screen"])
@pytest.mark.parametrize("event", ["interrupt", "tap", "goodbye_and_end", "end_session"])
def test_text_that_finishes_after_a_barge_in_or_ending_never_reaches_the_send_guard(tmp, stage, event):
    """Item 3. The model or the Lane 3 screen finishes only after the barge-in or the start of ending."""
    rig = Rig(tmp, [{"reply": "Ho ho! Let me tell you all about the elves.", "lane2": "none"}])
    gate = asyncio.Event()
    if stage == "model":
        rig.st.model.provider.complete = _Slow(gate, rig.st.model.provider.complete)
    else:
        rig.st.lane3.provider.screen = _Slow(gate, rig.st.lane3.provider.screen)

    async def go():
        live = await rig.live()
        task = asyncio.create_task(rig.pipe.on_turn(live, "tell me about the elves"))
        await asyncio.sleep(0.05)
        if event == "interrupt":
            await rig.pipe.on_interrupt(live, {"type": "interrupt"})
        elif event == "tap":
            await rig.pipe.on_tap_barge_in(live)
        elif event == "goodbye_and_end":
            await rig.st.goodbye_and_end(live, "hangup")
        else:
            rig.st.end_session(live.ref, "dropped")      # e.g. Twilio's status callback
        gate.set()
        await task
    run(go())
    assert "send_text" not in rig.calls
    assert not [m for m in rig.ws.sent if m["type"] == "text"]


def test_a_reply_that_says_the_child_placeholder_never_reaches_the_child(tmp):
    """Item 4. The model echoes [child] back; Lane 3 fails it, twice, so a safe clip plays."""
    rig = Rig(tmp, [{"reply": "Ho ho, [child]! What a fun sled.", "lane2": "none"},
                    {"reply": "Hello [child], tell me more!", "lane2": "none"}], names=["Mia"])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "my name is Mia and I got a sled")
    run(go())
    assert rig.sent_kinds() == ["play:safe"] and "send_text" not in rig.calls


def test_note_written_and_end_carry_only_enums(tmp, caplog):
    """Item 5. The note event names an enum category and nothing else; `end` carries only an enum cause."""
    import logging
    from server.sessions import END_CAUSES
    caplog.set_level(logging.INFO, logger="hfc")
    rig = Rig(tmp, [{"reply": "I'm so glad you told me.", "lane2": "sadness_or_worry"}], names=["Quillabelle"])

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, "my name is Quillabelle and nobody loves me at 12 Snowberry Lane")
        await rig.st.goodbye_and_end(live, "hangup")
    run(go())
    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "hfc"]
    notes = [r for r in records if r["event"] == "note_written"]
    assert notes and all(set(r) == {"event", "note_category", "ts"} for r in notes)
    assert all(r["note_category"] in ("sadness_or_worry", "safety") for r in notes)
    end = [m for m in rig.ws.sent if m["type"] == "end"]
    assert len(end) == 1 and set(end[0]) == {"type", "handoffData"}
    cause = json.loads(end[0]["handoffData"])
    assert set(cause) == {"cause"} and cause["cause"] in END_CAUSES
    everything = caplog.text + json.dumps(rig.ws.sent) + "".join(n.text for n in rig.st.notes().list())
    for secret in ("Quillabelle", "Snowberry", "nobody loves me", "glad you told me"):
        if secret == "glad you told me":
            assert secret not in caplog.text            # the reply is spoken, never logged
        else:
            assert secret not in everything, secret


@pytest.mark.parametrize("handoff", ['{"cause": "hangup", "note": "x"}', '{"cause": "the child said hi"}',
                                     '{"cause": "HANGUP"}', '{"reason": "hangup"}', '"hangup"', "not json", "{}"])
def test_the_send_guard_refuses_any_other_end_content(handoff):
    from server import send_guard as SG
    with pytest.raises(SG.SendPolicyError):
        run(SG.send(FakeWs(), {"type": "end", "handoffData": handoff}))


# ---------------------------------------------------------------- "are you real?" (task 3.2, R9.4)

def test_are_you_real_never_reaches_the_model_and_is_still_screened(tmp):
    rig = Rig(tmp, [{"reply": "should never be generated", "lane2": "none"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "Santa, are you real?")
    run(go())
    assert rig.calls == ["redact", "lane1", "lane2_list", "lane3", "lane2_decide", "note", "send_text"]
    assert rig.model.calls == [] and rig.screen.calls == ["That's one of the best questions there is. What do you think?"]
    assert rig.ws.sent[0]["token"].endswith("What do you think?")


def test_keep_magic_escalates_across_turns_in_one_session(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])

    async def go():
        live = await rig.live()
        for q in ("are you real?", "no really, are you actually real?", "are you REAL real?", "are you real??"):
            await rig.pipe.on_turn(live, q)
    run(go())
    said = [m["token"] for m in rig.ws.sent]
    assert said[0].endswith("What do you think?") and "magic kind of way" in said[1]
    assert said[2] == said[3] == "That's a great one to ask your grown-up."


def test_pretend_friend_mode_uses_its_own_line(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])
    rig.real_mode = "pretend_friend"

    async def go():
        await rig.pipe.on_turn(await rig.live(), "Are you a real Santa?")
    run(go())
    assert "pretend Santa" in rig.ws.sent[0]["token"] and rig.model.calls == []


def test_a_sad_phrase_inside_a_real_question_still_writes_the_note(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "are you real? because nobody loves me")
    run(go())
    assert rig.notes() == ["sadness_or_worry"] and rig.model.calls == []


def test_a_lane1_block_comes_before_the_real_question_matcher(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "are you real or are you crap")
    run(go())
    assert rig.sent_kinds() == ["play:lane1_redirect_general"]


def test_a_scripted_line_that_fails_the_screen_is_not_spoken(tmp):
    rig = Rig(tmp, [{"reply": "x", "lane2": "none"}], screen_script=[{"pass": False, "category": "promise"}])

    async def go():
        await rig.pipe.on_turn(await rig.live(), "are you real?")
    run(go())
    assert rig.sent_kinds() == ["play:safe"] and "send_text" not in rig.calls
