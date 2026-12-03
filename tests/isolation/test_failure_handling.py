"""Task 2.11: failure handling and the end sequence (R10.1, R10.5, R10.7, R10.8, R16.2, R16.3).

Mock model and screen, a fake relay socket, a temp data dir, and a fake clock. MOCK. Text that Lane 1 must block is
never written here: the one test that needs it loads a private eval phrasing by case ID and skips without it.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import server.pipeline as P
from server.app import create_app
from server.config import ROOT
from server.guardian.lane1 import Lane1, Rule, phrase_pattern
from server.providers.mock_model import MockModel
from server.providers.mock_screen import MockScreen

CLIPS = "https://assets.hfc.test/clips/santa/v1"
OK = {"reply": "Ho ho! Tell me more about that.", "lane2": "none"}
FAIL = {"error": "provider failure"}


class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_text(self, s: str) -> None:
        self.sent.append(json.loads(s))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class Rig:
    def __init__(self, tmp: Path, model_script, **extra):
        self.model = MockModel(script=model_script)
        deps = SimpleNamespace(auth_token="t", public_base="https://hfc.test", data_dir=tmp, clip_base=CLIPS,
                               author_test_secret="eval-author-secret-not-real", model=self.model,
                               screen=MockScreen(script=[{"pass": True}]), extra=extra)
        self.st = create_app(deps).state.hfc
        self.clock = Clock()
        self.pipe = P.Pipeline(self.st, clock=self.clock)
        self.ws = FakeWs()
        self.ref = None

    async def live(self):
        s = self.st.store().issue("author_test", ttl_s=60)
        self.ref = s.ref
        self.st.set_session_options(s.ref, first_names=(), real_mode="keep_magic")
        sid = "CA" + "b" * 32
        self.st.store().mark_connecting(s.ref, s.identity, sid)
        self.st.store().mark_active(s.ref, sid)
        return self.st.start_live(s.ref, sid, s.identity, self.ws)

    def sent(self) -> list[str]:
        """'text', 'play:<clip file>', or 'end:<cause>'."""
        out = []
        for m in self.ws.sent:
            if m["type"] == "text":
                out.append("text")
            elif m["type"] == "play":
                out.append("play:" + m["source"].rsplit("/", 1)[-1].removesuffix(".mp3"))
            else:
                out.append("end:" + json.loads(m["handoffData"])["cause"])
        return out

    def kinds(self) -> list[str]:
        return [k.split("__")[0] for k in self.sent()]

    def ended(self) -> bool:
        return self.st.store().get(self.ref).state == "ended"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory(prefix="hfc-fail-", ignore_cleanup_errors=True) as d:
        yield Path(d)


# ---------------------------------------------------------------- rotation and the consecutive-recovery limit
def test_recovery_clips_rotate_and_the_limit_ends_with_the_goodbye(tmp):
    rig = Rig(tmp, [FAIL])

    async def go():
        live = await rig.live()
        for _ in range(3):
            await rig.pipe.on_turn(live, "do you have a pet reindeer")

    run(go())
    s = rig.sent()
    assert s[0] == "play:recovery__1" and s[1] == "play:recovery__2"
    assert rig.kinds()[2:] == ["play:goodbye_error", "end:error"]
    assert rig.ended()


def test_a_spoken_reply_resets_the_recovery_count(tmp):
    rig = Rig(tmp, [FAIL])

    async def go():
        live = await rig.live()
        for step in (FAIL, FAIL, OK, FAIL, FAIL):
            rig.model.script, rig.model.calls = [step], []
            await rig.pipe.on_turn(live, "tell me about the elves")
        return live

    live = run(go())
    k = rig.kinds()
    assert k == ["play:recovery", "play:recovery", "text", "play:recovery", "play:recovery"]
    assert not live.ending and live.recoveries == 2


def test_a_stale_reply_number_does_not_count_or_play(tmp):
    rig = Rig(tmp, [OK])

    async def go():
        live = await rig.live()
        await rig.pipe._recover(live, gen=live.reply_gen - 1)
        return live

    live = run(go())
    assert rig.sent() == [] and live.recoveries == 0


def test_an_ask_again_failure_plays_a_recovery_clip(tmp):
    rig = Rig(tmp, [OK])
    real = rig.st.clip_for
    calls = {"n": 0}

    def flaky(live, kind):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("clip catalog failure")
        return real(live, kind)

    rig.st.clip_for = flaky

    async def go():
        live = await rig.live()
        await rig.pipe.on_empty_turn(live)

    run(go())
    assert rig.kinds() == ["play:recovery"]


# ---------------------------------------------------------------- TTS down
def tts_error(code=64111):
    return {"type": "error", "description": f"TTS provider failure (code: {code})"}


def test_tts_errors_past_the_threshold_end_with_the_goodbye(tmp):
    rig = Rig(tmp, [OK], consecutive_recovery_limit=10, tts_down_s=8.0)

    async def go():
        live = await rig.live()
        for t in (0.0, 5.0, 9.0):
            rig.clock.t = t
            await rig.pipe.on_error(live, tts_error(64112 if t else 64111))

    run(go())
    assert rig.kinds() == ["play:recovery", "play:recovery", "play:goodbye_error", "end:error"]
    assert rig.ended()


def test_a_reply_that_plays_cleanly_resets_the_tts_window(tmp):
    rig = Rig(tmp, [OK], consecutive_recovery_limit=10, tts_down_s=8.0)

    async def go():
        live = await rig.live()
        await rig.pipe.on_error(live, tts_error())          # t=0: TTS failed
        rig.clock.t = 4.0
        await rig.pipe.on_turn(live, "what do reindeer eat")   # a reply goes out, no error follows it
        rig.clock.t = 6.0
        await rig.pipe.on_turn(live, "do they like carrots")    # the next Turn: TTS counts as working again
        rig.clock.t = 9.0
        await rig.pipe.on_error(live, tts_error())          # a fresh window, not 9 s of TTS down
        return live

    live = run(go())
    assert rig.kinds() == ["play:recovery", "text", "text", "play:recovery"]
    assert not live.ending


def test_errors_that_are_not_tts_errors_play_nothing(tmp):
    rig = Rig(tmp, [OK])

    async def go():
        live = await rig.live()
        await rig.pipe.on_error(live, {"type": "error", "description": "something else (code: 64105)"})
        await rig.pipe.on_error(live, {"type": "error", "description": "no code"})
        return live

    live = run(go())
    assert rig.sent() == [] and live.tts_down_since is None


# ---------------------------------------------------------------- the child says goodbye
def test_a_child_goodbye_ends_warmly_without_the_model(tmp):
    rig = Rig(tmp, [OK])

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, "Okay, bye Santa!")

    run(go())
    assert rig.kinds() == ["play:goodbye_child", "end:goodbye"]
    assert rig.model.calls == [] and rig.ended()


def test_a_child_goodbye_still_gets_its_lane2_note(tmp):
    signals = yaml.safe_load((ROOT / "rules" / "lane2_signals.yaml").read_text(encoding="utf-8"))
    phrase = signals["sadness_or_worry"][0]
    rig = Rig(tmp, [OK])

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, f"{phrase}. Bye Santa!")

    run(go())
    assert rig.kinds() == ["play:goodbye_child", "end:goodbye"]
    assert len(rig.st.notes().list()) == 1 and rig.model.calls == []


def test_a_turn_that_is_not_a_goodbye_reaches_the_model(tmp):
    rig = Rig(tmp, [OK])

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, "I don't want to say goodbye")

    run(go())
    assert rig.kinds() == ["text"] and len(rig.model.calls) == 1


def test_lane1_runs_before_goodbye_recognition(tmp):
    path = ROOT / "guardian-private" / "eval_cases.yaml"
    if not path.exists():
        pytest.skip("private eval phrasings not present (guardian-private/ is git-ignored)")
    phrase = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]["harm-words-block-private"]
    rig = Rig(tmp, [OK])
    seed = rig.st.lane1
    rig.st.lane1 = Lane1(list(seed.rules) + [Rule("test_private_harm", "harm", phrase_pattern(phrase))],
                         floor_loaded=False, review_status="unreviewed")

    async def go():
        live = await rig.live()
        await rig.pipe.on_turn(live, f"{phrase}. Bye Santa!")
        return live

    live = run(go())
    assert rig.kinds() == ["play:lane1_redirect_harm"] and not live.ending and rig.model.calls == []


# ---------------------------------------------------------------- idle timeout
def test_no_turn_within_the_idle_timeout_ends_with_the_idle_goodbye(tmp):
    rig = Rig(tmp, [OK], idle_timeout_s=0.05)

    async def go():
        await rig.live()
        await asyncio.sleep(0.3)

    run(go())
    assert rig.kinds() == ["play:goodbye_idle", "end:idle"]
    assert rig.ended()


def test_listening_stops_the_idle_timer_and_any_state_change_restarts_it(tmp):
    rig = Rig(tmp, [OK], idle_timeout_s=0.15)

    async def go():
        live = await rig.live()
        await asyncio.sleep(0.1)
        rig.st.arm_idle(live, "listening")      # the child is talking: no idle goodbye however long it takes
        await asyncio.sleep(0.3)
        assert rig.sent() == []
        rig.st.arm_idle(live, "idle")           # back to idle: a full timeout again
        await asyncio.sleep(0.1)
        assert rig.sent() == []
        await asyncio.sleep(0.2)

    run(go())
    assert rig.kinds() == ["play:goodbye_idle", "end:idle"]


def test_ending_from_outside_cancels_the_idle_timer(tmp):
    # A status callback or connect-action ends the session without any page-state change.
    rig = Rig(tmp, [OK], idle_timeout_s=0.05)

    async def go():
        live = await rig.live()
        task = live.idle_task
        rig.st.end_session(live.ref, "dropped")
        await asyncio.sleep(0)
        return task

    task = run(go())
    assert task.cancelled() and rig.sent() == []


def test_an_ended_session_has_no_idle_timer_left(tmp):
    rig = Rig(tmp, [OK], idle_timeout_s=0.05)

    async def go():
        live = await rig.live()
        await rig.st.goodbye_and_end(live, "hangup")
        await asyncio.sleep(0.2)
        return live

    live = run(go())
    assert rig.kinds() == ["play:goodbye_hangup", "end:hangup"] and live.idle_task is None
