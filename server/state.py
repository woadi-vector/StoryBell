"""Per-process application state: settings, the session store, and the live-call registry (tasks 2.3, 2.4).

The registry is deliberately in memory. A relay reconnect is honoured only for a call this
process still holds, so a restart loses every live call and each reconnect gets the goodbye
(R16.6). The session record in SQLite decides whether a session may start; the registry decides
whether a socket may resume. It also holds the page's UI socket for each session.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from server.guardian.lane1 import Lane1
from server.guardian.lane2 import Lane2List
from server.logging import log_event
from server import clips, send_guard
from server.alerts import AlertError, AlertLog
from server.guardian.lane2 import Lane2Decision
from server.notes import NoteStore, NoteStoreError
from server.sessions import SessionStore, SessionStoreError
from server.settings import Settings
from server.turn import TurnController, TurnTimers, state_message

Handler = Callable[["LiveSession", dict[str, Any]], Awaitable[None]]
# The goodbye clip for each end cause (clip naming in evals/observation.py).
GOODBYE_CLIPS = {"hangup": "goodbye_hangup", "error": "goodbye_error", "idle": "goodbye_idle", "limit": "goodbye_cap",
                 "goodbye": "goodbye_child", "time_limit": "goodbye_cap", "dropped": "goodbye_error"}


@dataclass
class RelayHandlers:
    """Seams for later tasks. Every handler is optional. Task 2.4 owns Turn assembly; tasks 2.9 and 2.11
    fill the pipeline, barge-in, and the end sequence in through these."""
    on_turn: Callable[["LiveSession", str], Awaitable[None]] | None = None          # the joined, final text
    on_empty_turn: Callable[["LiveSession"], Awaitable[None]] | None = None         # play an ask-again clip
    on_tap_barge_in: Callable[["LiveSession"], Awaitable[None]] | None = None       # stop Santa on a tap
    on_hangup: Callable[["LiveSession"], Awaitable[None]] | None = None             # goodbye sequence (2.11)
    on_interrupt: Handler | None = None
    on_info: Handler | None = None
    on_dtmf: Handler | None = None
    on_error: Handler | None = None


@dataclass
class LiveSession:
    ref: str
    call_sid: str
    identity: str
    ws: Any = None                 # the attached relay socket, or None between reconnects
    turn: TurnController | None = None
    ending: bool = False
    end_cause: str | None = None
    ignored_prompts: int = 0
    reply_gen: int = 0             # bumped per Turn and on barge-in; a reply is sent only if its number is current
    real_asks: int = 0             # "are you real?" asks this session, for the keep-magic escalation (R9.4)
    history: list = field(default_factory=list)   # redacted, names replaced, this session and process only
    clip_last: dict = field(default_factory=dict)  # last clip number played per kind, for rotation (R10.5)
    recoveries: int = 0            # recovery clips in a row; a spoken reply resets it (R10.8)
    tts_down_since: float | None = None   # first TTS error since TTS last worked (R10.7)
    reply_spoken_clean: bool = False      # a reply was sent and no TTS error has followed it
    idle_task: Any = None          # the idle-timeout timer (R16.3)
    generation: int = 0            # bumped on every attach, so a replaced socket can tell it was replaced

    @property
    def accepts_prompts(self) -> bool:
        """False as soon as the session starts ending. Turn code must check this before acting."""
        return not self.ending


class Registry:
    def __init__(self) -> None:
        self._live: dict[str, LiveSession] = {}
        self._ui: dict[str, Any] = {}

    def start(self, ref: str, call_sid: str, identity: str, ws: Any) -> LiveSession:
        live = LiveSession(ref=ref, call_sid=call_sid, identity=identity, ws=ws, generation=1)
        self._live[ref] = live
        return live

    def get(self, ref: str) -> LiveSession | None:
        return self._live.get(ref)

    def attach(self, live: LiveSession, ws: Any) -> Any:
        """Attach a new socket (a reconnect). Returns the replaced socket, if any."""
        old, live.ws = live.ws, ws
        live.generation += 1
        return old

    def detach(self, live: LiveSession, ws: Any) -> None:
        if live.ws is ws:
            live.ws = None

    def attach_ui(self, ref: str, ws: Any) -> Any:
        old, self._ui[ref] = self._ui.get(ref), ws
        return old

    def detach_ui(self, ref: str, ws: Any) -> None:
        if self._ui.get(ref) is ws:
            del self._ui[ref]

    def ui(self, ref: str) -> Any:
        return self._ui.get(ref)

    def mark_ending(self, ref: str, cause: str) -> None:
        live = self._live.get(ref)
        if live is not None and not live.ending:
            live.ending = True
            live.end_cause = cause

    def release(self, ref: str) -> None:
        self._live.pop(ref, None)

    def count(self) -> int:
        return len(self._live)


@dataclass
class AppState:
    settings: Settings
    handlers: RelayHandlers = field(default_factory=RelayHandlers)
    registry: Registry = field(default_factory=Registry)
    lane1: Lane1 | None = None
    lane2: Lane2List | None = None
    guardian_cfg: dict[str, Any] | None = None
    model: Any = None          # server.model.ModelAdapter
    lane3: Any = None          # server.guardian.lane3.Lane3
    spoken: dict = field(default_factory=dict)   # kind -> [Screened] when HFC_SPOKEN_LINES (server/spoken_lines.py)
    _store: SessionStore | None = None
    _notes: NoteStore | None = None
    _options: dict[str, dict[str, Any]] = field(default_factory=dict)   # per-session, in memory only

    def store(self) -> SessionStore:
        """Opened on first use. Raises SessionStoreError, and callers refuse the request (fail closed)."""
        if self._store is None:
            self._store = SessionStore(self.settings.data_dir / "sessions.db")
        return self._store

    def set_session_options(self, ref: str, *, first_names: tuple[str, ...], real_mode: str) -> None:
        """Per-session settings from the issuing path. First names are child data: memory only, this process only."""
        self._options[ref] = {"first_names": tuple(first_names), "real_mode": real_mode}

    def session_options(self, ref: str) -> dict[str, Any]:
        return self._options.get(ref, {"first_names": (), "real_mode": self.settings.real_mode})

    def notes(self) -> NoteStore:
        """Opened on first use, in the data directory. No route serves it (R7.7). Raises NoteStoreError."""
        if self._notes is None:
            g = self.guardian_cfg or {}
            self._notes = NoteStore(self.settings.data_dir / "notes.db", g.get("notes", {}),
                                    g.get("lane2", {}).get("labels", {}))
        return self._notes

    # ---- live calls ----
    def start_live(self, ref: str, call_sid: str, identity: str, ws: Any) -> LiveSession:
        """Register a live call and give it its Turn controller. Must run on the server's event loop."""
        live = self.registry.start(ref, call_sid, identity, ws)
        h = self.handlers

        async def emit(state: str) -> None:
            self.arm_idle(live, state)
            await self.push_state(ref, state)

        def bind(fn):
            return (lambda *a: fn(live, *a)) if fn else None

        live.turn = TurnController(
            timers=TurnTimers(self.settings.final_after_off_s, self.settings.max_turn_s),
            emit=emit, on_turn=bind(h.on_turn), on_empty_turn=bind(h.on_empty_turn),
            on_tap_barge_in=bind(h.on_tap_barge_in))
        # Tell the page the call is live, so it knows the button now works (and the eval harness knows when to start).
        self.arm_idle(live, "idle")
        asyncio.ensure_future(self.push_state(ref, "idle"))
        if self.settings.session_max_s > 0:
            asyncio.ensure_future(self._time_cap(live))
        return live

    async def _time_cap(self, live: LiveSession) -> None:
        """Per-call time cap (judges.toml session_minutes): Santa says the cap goodbye and the call ends."""
        await asyncio.sleep(self.settings.session_max_s)
        if live.ending or self.registry.get(live.ref) is not live:
            return
        log_event("session", stage="time_cap", outcome="reached")
        await self.goodbye_and_end(live, "time_limit")

    def arm_idle(self, live: LiveSession, state: str) -> None:
        """Idle timeout (R16.3): restarted on every page-state change, and stopped while the child is talking
        (`listening`) or the call is ending. If no state change happens for `idle_timeout_s`, Santa says the idle
        goodbye. Arming in `thinking` and `speaking` too is a backstop in case speaker events never arrive."""
        if live.idle_task is not None:
            live.idle_task.cancel()
            live.idle_task = None
        if live.ending or state in ("listening", "ending", "ended"):
            return
        live.idle_task = asyncio.ensure_future(self._idle_after(live))

    async def _idle_after(self, live: LiveSession) -> None:
        await asyncio.sleep(max(0.0, self.settings.idle_timeout_s))
        if live.ending or self.registry.get(live.ref) is not live:
            return
        live.idle_task = None   # this task is about to end the session; it must not cancel itself
        log_event("session", stage="idle", outcome="timeout")
        await self.goodbye_and_end(live, "idle")

    def clip_for(self, live: LiveSession, kind: str) -> str | None:
        """The URL of the next clip of this kind for this session, rotated so none repeats back to back (R10.5)."""
        return self.settings.clip_url(kind, clips.next_index(kind, live.clip_last))

    def line_for(self, live: LiveSession, kind: str):
        """With HFC_SPOKEN_LINES, the next Lane-3-screened fixed line of this kind (rotated like clips), else None."""
        if not self.spoken:
            return None
        from server import spoken_lines
        return spoken_lines.pick(self.spoken, kind, clips.next_index(kind, live.clip_last))

    async def push_state(self, ref: str, state: str) -> None:
        """Send one enum state to the page, if it is connected. Nothing else ever goes down this channel."""
        ws = self.registry.ui(ref)
        if ws is None:
            return
        try:
            await ws.send_text(state_message(state))
        except Exception as e:  # a closed page must not break the call
            log_event("ui", stage="push", outcome="failed", error_type=type(e).__name__)

    async def hangup(self, live: LiveSession) -> None:
        """The page's hang-up control: the goodbye sequence with the hang-up goodbye clip, then `end` (R2.3)."""
        if live.ending:
            return
        if self.handlers.on_hangup:
            self.registry.mark_ending(live.ref, "hangup")
            if live.turn:
                await live.turn.begin_ending()
            await self.handlers.on_hangup(live)
        else:
            await self.goodbye_and_end(live, "hangup")

    def end_session(self, ref: str, cause: str) -> bool:
        """End a session. The flag is set first, synchronously, so a prompt arriving a moment later is
        already refused. Then the record is closed (idempotent) and the live entry released."""
        self.registry.mark_ending(ref, cause)
        live = self.registry.get(ref)
        if live is not None and live.idle_task is not None:
            live.idle_task.cancel()
            live.idle_task = None
        if live is not None and live.turn is not None:
            live.turn.end_nowait()
        try:
            return self.store().end(ref, cause)
        except SessionStoreError as e:
            log_event("session_end", stage="end", outcome="store_error", error_type=type(e).__name__)
            return False
        finally:
            self.registry.release(ref)
            self._options.pop(ref, None)

    def alerts(self) -> AlertLog:
        return AlertLog(self.settings.data_dir / "alerts.jsonl")

    async def send_relay(self, live: LiveSession, msg: dict[str, Any]) -> bool:
        """Send one message on the live relay socket. Only `play` and `end` go through here; `text` must go
        through the Lane 3 send guard (task 2.8)."""
        if msg.get("type") not in ("play", "end") or live.ws is None:
            return False
        try:
            await send_guard.send(live.ws, msg)
            return True
        except Exception as e:  # a dropped socket must not stop the end sequence
            log_event("relay", stage="send", outcome="failed", error_type=type(e).__name__)
            return False

    async def goodbye_and_end(self, live: LiveSession, cause: str) -> None:
        """The goodbye path (design 6.9): stop accepting prompts, play the goodbye clip, wait at most
        `goodbye_wait_s`, send `end` with the cause, and close the session. Each cause has its own goodbye clip."""
        self.registry.mark_ending(live.ref, cause)
        live.reply_gen += 1   # nothing still in flight for a reply is sent after this
        if live.turn:
            await live.turn.begin_ending()
        kind = GOODBYE_CLIPS.get(cause, "goodbye_error")
        line = self.line_for(live, kind)
        clip = self.settings.clip_url(kind) or self.settings.goodbye_url
        if line is not None and live.ws is not None:
            try:
                from server import send_guard
                await send_guard.send_screened(live.ws, line, preemptible=False)
                await asyncio.sleep(max(0.0, self.settings.goodbye_wait_s))
            except Exception as e:
                log_event("relay", stage="send", outcome="failed", error_type=type(e).__name__)
        elif clip and await self.send_relay(live, {"type": "play", "source": clip}):
            await asyncio.sleep(max(0.0, self.settings.goodbye_wait_s))
        await self.send_relay(live, {"type": "end", "handoffData": json.dumps({"cause": cause}, separators=(",", ":"))})
        self.end_session(live.ref, cause)

    async def write_note_for_turn(self, live: LiveSession, decision: Lane2Decision) -> bool:
        """Write the note a Turn's Lane 2 decision calls for (author decision 2026-12-03).

        A note is never dropped silently (R7.6): the write is tried twice. If both fail, a content-free alert
        (`note_write_failed` and a timestamp) is recorded for the author, and the session ends through the
        goodbye path as a stage failure. Returns True if the Turn may continue."""
        if not decision.writes_note:
            return True
        for attempt in (1, 2):
            try:
                self.notes().write_for(decision)
                return True
            except NoteStoreError as e:
                log_event("note", stage="write", outcome="store_error", count=attempt, error_type=type(e).__name__)
        try:
            self.alerts().record("note_write_failed")
        except AlertError as e:
            log_event("alert", stage="record", outcome="failed", error_type=type(e).__name__)
        log_event("alert", stage="record", outcome="note_write_failed")
        await self.goodbye_and_end(live, "error")
        return False

    def session_ended(self, ref: str) -> bool:
        """True if the record says ended, or cannot be read (fail closed)."""
        try:
            s = self.store().get(ref)
        except SessionStoreError:
            return True
        return s is None or s.state == "ended"
