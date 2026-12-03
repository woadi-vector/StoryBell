"""Turn assembly (task 2.4; R2.2, R2.4, R2.5, R2.6, R4.2, R4.4, R19.4).

One TurnController per live call. It owns the state the child sees and the buffer of final
prompts for the Turn in progress.

  idle -> (button on) -> listening -> (button off, or max_turn_ms) -> closing -> thinking -> idle
                                       closing is shown to the page as "thinking": the server waits
                                       up to final_after_off_ms for the last final prompt, then hands
                                       the joined text to the Turn pipeline.

Rules:
- Only final prompts (`last: true`) are kept. Partial prompts are dropped on arrival and never stored.
- A prompt is kept only while the state is `listening`, or `closing` (the last-final window that belongs
  to the same Turn). In every other state it is discarded before anything can read it. Nothing downstream
  (redaction, Lane 1, the model) ever sees a discarded prompt (R2.4, isolation test 9).
- Prompts are held in memory for one Turn and cleared when the Turn is handed off, ended, or dropped.
  They are never logged. Counters record only how many.
- Once ending or ended, every prompt is discarded and every button press is ignored.

The pipeline itself (`on_turn`), the ask-again clip (`on_empty_turn`), and barge-in by tap
(`on_tap_barge_in`) are seams filled by tasks 2.9 and 2.11. This module only decides when a Turn
begins and ends and what text it holds.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from server.logging import log_event

UI_STATES = frozenset({"idle", "listening", "thinking", "speaking", "ending", "ended"})
_PHASE_TO_UI = {"closing": "thinking"}
MAX_UI_MESSAGE_BYTES = 64


def state_message(state: str) -> str:
    """The only message the server sends to the page: an enum state, at most 64 bytes."""
    if state not in UI_STATES:
        raise ValueError("unknown state")
    msg = json.dumps({"t": "state", "v": state}, separators=(",", ":"))
    assert len(msg.encode("utf-8")) <= MAX_UI_MESSAGE_BYTES
    return msg


@dataclass(frozen=True)
class TurnTimers:
    final_after_off_s: float   # timing.app.final_after_off_ms
    max_turn_s: float          # timing.app.max_turn_ms


@dataclass
class TurnStats:
    """Counts only. Never content."""
    accepted: int = 0
    discarded: int = 0         # arrived outside listening/closing
    partial_dropped: int = 0   # last was not true
    empty_prompts: int = 0
    overflow: int = 0          # buffer limit hit
    turns: int = 0             # handed to the pipeline with text
    empty_turns: int = 0       # ended with nothing to hand off
    ignored_buttons: int = 0
    max_turn_hits: int = 0


Emit = Callable[[str], Awaitable[None]]


@dataclass
class TurnController:
    timers: TurnTimers
    emit: Emit
    on_turn: Callable[[str], Awaitable[None]] | None = None
    on_empty_turn: Callable[[], Awaitable[None]] | None = None
    on_tap_barge_in: Callable[[], Awaitable[None]] | None = None
    max_finals: int = 40
    max_chars: int = 8000
    stats: TurnStats = field(default_factory=TurnStats)
    phase: str = "idle"
    _buf: list[str] = field(default_factory=list)
    _chars: int = 0
    _gen: int = 0
    _tasks: set = field(default_factory=set)
    _loop: Any = None

    def __post_init__(self) -> None:
        self._loop = asyncio.get_running_loop()

    # ---- what the page sees ----
    @property
    def state(self) -> str:
        return _PHASE_TO_UI.get(self.phase, self.phase)

    @property
    def listening(self) -> bool:
        return self.phase in ("listening", "closing")

    @property
    def buffered(self) -> int:
        return len(self._buf)

    async def _set(self, phase: str) -> None:
        before = self.state
        self.phase = phase
        if self.state != before:
            try:
                await self.emit(self.state)
            except Exception as e:  # a page that is gone must not stop the call
                log_event("turn", stage="emit", outcome="failed", error_type=type(e).__name__)

    def _clear(self) -> None:
        self._buf.clear()
        self._chars = 0

    def _spawn(self, coro: Awaitable[None]) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    def _cancel_tasks(self) -> None:
        for t in list(self._tasks):
            t.cancel()

    # ---- inputs ----
    async def button_on(self) -> None:
        if self.phase == "speaking":
            # Barge-in by tap (design 6.7): stop Santa first, then listen.
            if self.on_tap_barge_in:
                await self.on_tap_barge_in()
            if self.phase != "speaking":  # something else ended the call meanwhile
                return
        elif self.phase != "idle":
            self.stats.ignored_buttons += 1
            return
        self._gen += 1
        self._clear()
        await self._set("listening")
        self._spawn(self._max_turn(self._gen))

    async def button_off(self) -> None:
        if self.phase != "listening":
            self.stats.ignored_buttons += 1
            return
        await self._close_listening()

    async def _max_turn(self, gen: int) -> None:
        await asyncio.sleep(self.timers.max_turn_s)
        if self.phase == "listening" and self._gen == gen:
            self.stats.max_turn_hits += 1
            log_event("turn", stage="listening", outcome="max_turn")
            await self._close_listening()

    async def _close_listening(self) -> None:
        gen = self._gen
        self._cancel_current_timers()
        await self._set("closing")  # the page now shows "thinking"
        self._spawn(self._finish(gen))

    def _cancel_current_timers(self) -> None:
        current = asyncio.current_task()
        for t in list(self._tasks):
            if t is not current:
                t.cancel()

    async def _finish(self, gen: int) -> None:
        await asyncio.sleep(self.timers.final_after_off_s)  # the last final prompt may still arrive
        if self.phase != "closing" or self._gen != gen:
            return
        text = " ".join(self._buf).strip()
        self._clear()  # the buffer never outlives hand-off
        self.phase = "thinking"
        log_event("turn", stage="handoff", outcome="turn" if text else "empty_turn")
        try:
            if text:
                self.stats.turns += 1
                if self.on_turn:
                    await self.on_turn(text)
                else:
                    log_event("turn", stage="handoff", outcome="no_handler")   # pipeline not wired: evals fail fast
            else:
                self.stats.empty_turns += 1
                if self.on_empty_turn:
                    await self.on_empty_turn()
                else:
                    log_event("turn", stage="handoff", outcome="no_handler")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # the pipeline's handlers catch their own errors and play a recovery clip; last resort
            log_event("turn", stage="handoff", outcome="failed", error_type=type(e).__name__)
        if self.phase == "thinking" and self._gen == gen:
            await self._set("idle")

    async def prompt(self, text: Any, last: Any) -> bool:
        """Offer one prompt. True only if it was kept in the Turn buffer."""
        if last is not True:
            self.stats.partial_dropped += 1
            return False
        if not self.listening:
            self.stats.discarded += 1
            log_event("turn", stage="prompt", outcome="discarded_not_listening")
            return False
        if not isinstance(text, str) or not text.strip():
            self.stats.empty_prompts += 1
            return False
        if len(self._buf) >= self.max_finals or self._chars + len(text) > self.max_chars:
            self.stats.overflow += 1
            log_event("turn", stage="prompt", outcome="buffer_full")
            return False
        self._buf.append(text.strip())
        self._chars += len(text)
        self.stats.accepted += 1
        return True

    # ---- speaker events (task 2.9 wires these) ----
    async def set_speaking(self, speaking: bool) -> None:
        if speaking and self.phase in ("thinking", "idle"):
            await self._set("speaking")
        elif not speaking and self.phase == "speaking":
            await self._set("idle")

    # ---- ending ----
    async def begin_ending(self) -> None:
        if self.phase in ("ending", "ended"):
            return
        self._clear()
        self._gen += 1
        self._cancel_current_timers()
        await self._set("ending")

    def end_nowait(self) -> None:
        """Synchronous, thread-safe end, for the session record being closed from any path. Safe to call
        from outside the event loop: it only changes plain fields and schedules the rest on the loop."""
        self._clear()
        self._gen += 1
        self.phase = "ended"
        try:
            self._loop.call_soon_threadsafe(self._after_end)
        except RuntimeError:  # loop already closed
            pass

    def _after_end(self) -> None:
        self._cancel_tasks()
        self._spawn(self._emit_ended())

    async def _emit_ended(self) -> None:
        try:
            await self.emit("ended")
        except Exception as e:
            log_event("turn", stage="emit", outcome="failed", error_type=type(e).__name__)
