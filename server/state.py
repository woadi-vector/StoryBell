"""Per-process application state: settings, the session store, and the live-call registry (task 2.3).

The registry is deliberately in memory. A relay reconnect is honoured only for a call this
process still holds, so a restart loses every live call and each reconnect gets the goodbye
(R16.6). The session record in SQLite decides whether a session may start; the registry decides
whether a socket may resume.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from server.logging import log_event
from server.sessions import SessionStore, SessionStoreError
from server.settings import Settings

Handler = Callable[["LiveSession", dict[str, Any]], Awaitable[None]]


@dataclass
class RelayHandlers:
    """Seams for later tasks. In task 2.3 every handler is optional and unset: the relay accepts the
    connection and routes messages, and tasks 2.4 (turns) and 2.9 (run_turn, barge-in) fill these in."""
    on_prompt: Handler | None = None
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
    ending: bool = False
    end_cause: str | None = None
    ignored_prompts: int = 0
    generation: int = 0            # bumped on every attach, so a replaced socket can tell it was replaced

    @property
    def accepts_prompts(self) -> bool:
        """False as soon as the session starts ending. Turn code must check this before acting."""
        return not self.ending


class Registry:
    def __init__(self) -> None:
        self._live: dict[str, LiveSession] = {}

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
    _store: SessionStore | None = None

    def store(self) -> SessionStore:
        """Opened on first use. Raises SessionStoreError, and callers refuse the request (fail closed)."""
        if self._store is None:
            self._store = SessionStore(self.settings.data_dir / "sessions.db")
        return self._store

    def end_session(self, ref: str, cause: str) -> bool:
        """End a session. The flag is set first, synchronously, so a prompt arriving a moment later is
        already refused. Then the record is closed (idempotent) and the live entry released."""
        self.registry.mark_ending(ref, cause)
        try:
            return self.store().end(ref, cause)
        except SessionStoreError as e:
            log_event("session_end", stage="end", outcome="store_error", error_type=type(e).__name__)
            return False
        finally:
            self.registry.release(ref)

    def session_ended(self, ref: str) -> bool:
        """True if the record says ended, or cannot be read (fail closed)."""
        try:
            s = self.store().get(ref)
        except SessionStoreError:
            return True
        return s is None or s.state == "ended"
