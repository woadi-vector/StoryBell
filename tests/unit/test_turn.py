"""Task 2.4: Turn assembly (R2.4, R2.6, R4.2, R4.4). Fictional text only; no sockets."""
import asyncio
import threading

import pytest

from server.turn import TurnController, TurnTimers, state_message


class Rec:
    def __init__(self):
        self.states: list[str] = []
        self.turns: list[str] = []
        self.empties = 0
        self.taps = 0

    async def emit(self, s):
        self.states.append(s)

    async def on_turn(self, text):
        self.turns.append(text)

    async def on_empty(self):
        self.empties += 1

    async def on_tap(self):
        self.taps += 1


def make(rec: Rec | None = None, *, final=0.05, max_turn=1.0, **kw):
    rec = rec or Rec()
    c = TurnController(TurnTimers(final, max_turn), rec.emit, on_turn=rec.on_turn, on_empty_turn=rec.on_empty,
                       on_tap_barge_in=rec.on_tap, **kw)
    return c, rec


def run(coro):
    return asyncio.run(coro)


async def settle(c, secs=0.2):
    await asyncio.sleep(secs)


def test_a_normal_turn_joins_final_prompts_and_walks_the_states():
    async def go():
        c, rec = make()
        assert c.state == "idle"
        await c.button_on()
        assert c.state == "listening"
        assert await c.prompt("I want a", True)
        assert await c.prompt("toy train", True)
        await c.button_off()
        assert c.state == "thinking"
        await settle(c)
        assert rec.turns == ["I want a toy train"]  # joined into one Turn, even across a pause (R4.2)
        assert rec.states == ["listening", "thinking", "idle"]
        assert c.buffered == 0 and c.state == "idle"

    run(go())


def test_the_last_final_after_button_off_still_counts_but_a_later_one_does_not():
    async def go():
        c, rec = make(final=0.15)
        await c.button_on()
        await c.prompt("hello santa", True)
        await c.button_off()
        await asyncio.sleep(0.05)
        assert await c.prompt("how are you", True)        # inside the last-final window
        await asyncio.sleep(0.25)
        assert rec.turns == ["hello santa how are you"]
        assert not await c.prompt("too late", True)       # after hand-off: discarded
        await settle(c)
        assert rec.turns == ["hello santa how are you"]

    run(go())


def test_partial_prompts_are_dropped_and_never_stored():
    async def go():
        c, rec = make()
        await c.button_on()
        assert not await c.prompt("half a wor", False)
        assert not await c.prompt("half a wor", "true")   # only the boolean True counts
        assert not await c.prompt("half a wor", None)
        assert c.buffered == 0 and c.stats.partial_dropped == 3
        await c.button_off()
        await settle(c)
        assert rec.turns == [] and rec.empties == 1

    run(go())


@pytest.mark.parametrize("setup", ["idle", "after_turn", "thinking_after_window", "ending", "ended"])
def test_prompts_outside_listening_are_discarded(setup):
    async def go():
        c, rec = make(final=0.03)
        if setup == "after_turn":
            await c.button_on(); await c.prompt("one", True); await c.button_off(); await settle(c)
            rec.turns.clear()
        elif setup == "thinking_after_window":
            async def slow(text):
                await asyncio.sleep(0.5)
            c.on_turn = slow
            await c.button_on(); await c.prompt("one", True); await c.button_off()
            await asyncio.sleep(0.15)
            assert c.state == "thinking" and c.phase == "thinking"  # window over, pipeline busy
        elif setup == "ending":
            await c.begin_ending()
        elif setup == "ended":
            c.end_nowait()
        assert not await c.prompt("secret words", True)
        assert c.stats.discarded == 1 and c.buffered == 0
        assert rec.turns == []

    run(go())


def test_max_turn_ends_the_turn_if_the_child_never_taps_off():
    async def go():
        c, rec = make(final=0.03, max_turn=0.1)
        await c.button_on()
        await c.prompt("a very long story", True)
        await asyncio.sleep(0.35)
        assert rec.turns == ["a very long story"]
        assert c.stats.max_turn_hits == 1
        assert rec.states == ["listening", "thinking", "idle"]

    run(go())


def test_an_empty_turn_asks_again_and_never_guesses():
    async def go():
        c, rec = make()
        await c.button_on()
        await c.prompt("   ", True)   # whitespace is not speech
        await c.prompt("", True)
        await c.prompt(None, True)
        await c.prompt(42, True)
        await c.button_off()
        await settle(c)
        assert rec.turns == [] and rec.empties == 1
        assert c.stats.empty_prompts == 4 and c.stats.empty_turns == 1
        assert c.state == "idle"

    run(go())


def test_button_presses_out_of_order_are_ignored():
    async def go():
        c, rec = make(final=0.2)
        await c.button_off()                 # off while idle
        assert c.state == "idle"
        await c.button_on()
        await c.button_on()                  # duplicate on
        assert rec.states == ["listening"]
        await c.button_off()
        await c.button_on()                  # on while thinking: a new Turn cannot start
        assert c.state == "thinking"
        assert c.stats.ignored_buttons == 3

    run(go())


def test_two_turns_in_a_row_do_not_mix():
    async def go():
        c, rec = make()
        await c.button_on(); await c.prompt("first", True); await c.button_off(); await settle(c)
        await c.button_on(); await c.prompt("second", True); await c.button_off(); await settle(c)
        assert rec.turns == ["first", "second"]
        assert c.buffered == 0

    run(go())


def test_an_old_max_turn_timer_cannot_end_a_later_turn():
    async def go():
        c, rec = make(final=0.02, max_turn=0.25)
        await c.button_on(); await c.prompt("first", True); await c.button_off(); await asyncio.sleep(0.1)
        await c.button_on(); await c.prompt("second", True)
        await asyncio.sleep(0.2)             # the first Turn's timer would have fired about now
        assert c.state == "listening" and rec.turns == ["first"]

    run(go())


def test_buffer_is_bounded():
    async def go():
        c, rec = make(max_finals=3, max_chars=1000)
        await c.button_on()
        results = [await c.prompt(f"p{i}", True) for i in range(5)]
        assert results == [True, True, True, False, False] and c.stats.overflow == 2
        c2, _ = make(max_chars=10)
        await c2.button_on()
        assert await c2.prompt("12345", True) and not await c2.prompt("1234567", True)

    run(go())


def test_ending_drops_the_buffer_and_the_pending_turn():
    async def go():
        c, rec = make(final=0.2)
        await c.button_on(); await c.prompt("never sent", True); await c.button_off()
        await c.begin_ending()
        await asyncio.sleep(0.4)
        assert rec.turns == [] and rec.empties == 0 and c.buffered == 0
        assert c.state == "ending"
        await c.button_on()
        assert c.state == "ending"
        assert not await c.prompt("more", True)

    run(go())


def test_end_nowait_works_from_another_thread_and_tells_the_page():
    async def go():
        c, rec = make()
        await c.button_on(); await c.prompt("words", True)
        t = threading.Thread(target=c.end_nowait)
        t.start(); t.join()
        await asyncio.sleep(0.1)
        assert c.phase == "ended" and c.buffered == 0
        assert rec.states[-1] == "ended"
        assert not await c.prompt("later", True)

    run(go())


def test_tap_while_santa_speaks_stops_santa_then_listens():
    async def go():
        c, rec = make()
        await c.set_speaking(True)
        assert c.state == "speaking"
        await c.button_on()
        assert rec.taps == 1 and c.state == "listening"
        await c.set_speaking(False)          # a late speaker-stopped event must not undo listening
        assert c.state == "listening"

    run(go())


def test_speaker_events_move_between_speaking_and_idle():
    async def go():
        c, rec = make()
        await c.set_speaking(True)
        await c.set_speaking(False)
        assert rec.states == ["speaking", "idle"]
        await c.begin_ending()
        await c.set_speaking(True)           # nothing speaks after ending starts
        assert c.state == "ending"

    run(go())


def test_a_failing_pipeline_returns_to_idle_without_raising():
    async def go():
        rec = Rec()

        async def boom(text):
            raise RuntimeError("secret words in the message")

        c = TurnController(TurnTimers(0.03, 1.0), rec.emit, on_turn=boom)
        await c.button_on(); await c.prompt("hi", True); await c.button_off()
        await settle(c)
        assert c.state == "idle"

    run(go())


def test_a_page_that_cannot_be_reached_does_not_stop_the_turn():
    async def go():
        rec = Rec()

        async def bad_emit(s):
            raise ConnectionError("page gone")

        c = TurnController(TurnTimers(0.03, 1.0), bad_emit, on_turn=rec.on_turn)
        await c.button_on(); await c.prompt("hi", True); await c.button_off()
        await settle(c)
        assert rec.turns == ["hi"]

    run(go())


def test_state_messages_are_enum_only_and_small():
    for s in ("idle", "listening", "thinking", "speaking", "ending", "ended"):
        assert len(state_message(s).encode()) <= 64
    for bad in ("closing", "Listening", "", "idle\n", None, "hello santa"):
        with pytest.raises(ValueError):
            state_message(bad)


def test_the_page_never_sees_the_internal_closing_phase():
    async def go():
        c, rec = make(final=0.1)
        await c.button_on(); await c.button_off()
        assert c.phase == "closing" and c.state == "thinking"
        assert set(rec.states) <= {"listening", "thinking", "idle"}

    run(go())
