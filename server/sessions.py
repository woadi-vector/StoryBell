"""Session records: issued, connecting, active, ended (task 2.1; R1.4, R1.6).

SQLite in WAL mode. Every transition is one conditional UPDATE, so it is atomic: two racing
requests cannot both win. States only move forward, and a trigger in the database refuses any
write that would reopen an ended session or skip a state. A session carries at most one call.

Fail closed: if the store cannot be opened or read, every method raises SessionStoreError and
the caller must refuse the request. Nothing here stores transcripts, replies, or names.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from server.tokens import IDENTITY_RE

STATES = ("issued", "connecting", "active", "ended")
# One kind per login, so the limiter can count each judge account separately (author decision 2026-12-02).
KINDS = frozenset({"judge_twilio", "judge_kiroween", "author_test"})
# Enum-shaped, content-free causes. Task 2.11 chooses which to use where.
END_CAUSES = frozenset({"hangup", "goodbye", "idle", "time_limit", "dropped", "takeover", "error",
                        "expired", "limit", "refused"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  ref TEXT PRIMARY KEY,
  identity TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('judge_twilio','judge_kiroween','author_test')),
  state TEXT NOT NULL CHECK (state IN ('issued','connecting','active','ended')),
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  call_sid TEXT UNIQUE,
  pin_ok_at REAL,
  started_at REAL,
  ended_at REAL,
  end_cause TEXT
);
CREATE TRIGGER IF NOT EXISTS sessions_forward_only
BEFORE UPDATE OF state ON sessions
WHEN NOT (
  (OLD.state = 'issued'     AND NEW.state IN ('connecting','ended')) OR
  (OLD.state = 'connecting' AND NEW.state IN ('active','ended')) OR
  (OLD.state = 'active'     AND NEW.state = 'ended') OR
  (OLD.state = NEW.state)
)
BEGIN SELECT RAISE(ABORT, 'illegal session state change'); END;
CREATE TRIGGER IF NOT EXISTS sessions_ended_is_final
BEFORE UPDATE ON sessions
WHEN OLD.state = 'ended'
BEGIN SELECT RAISE(ABORT, 'session already ended'); END;
"""


class SessionStoreError(RuntimeError):
    """The session store is unreadable or unwritable. Callers must refuse (fail closed)."""


class SessionConflict(SessionStoreError):
    """A write broke a uniqueness or state rule (for example a reused call_sid)."""


@dataclass(frozen=True)
class Session:
    ref: str
    identity: str
    kind: str
    state: str
    created_at: float
    expires_at: float
    call_sid: str | None
    pin_ok_at: float | None
    started_at: float | None
    ended_at: float | None
    end_cause: str | None


_COLUMNS = ("ref, identity, kind, state, created_at, expires_at, call_sid, pin_ok_at, "
            "started_at, ended_at, end_cause")


class SessionStore:
    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time):
        self._path = str(path)
        self._clock = clock
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            c = self._conn()
            try:
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(_SCHEMA)
            finally:
                c.close()
        except (sqlite3.Error, OSError) as e:
            raise SessionStoreError(type(e).__name__) from None

    def _conn(self) -> sqlite3.Connection:
        # One short-lived connection per call keeps this safe across threads.
        try:
            c = sqlite3.connect(self._path, timeout=5.0, isolation_level=None)
            c.execute("PRAGMA busy_timeout=5000")
            return c
        except sqlite3.Error as e:
            raise SessionStoreError(type(e).__name__) from None

    def _run(self, sql: str, params: tuple = ()) -> int:
        """Run one write statement and return the number of rows it changed."""
        try:
            c = self._conn()
            try:
                return c.execute(sql, params).rowcount
            finally:
                c.close()
        except sqlite3.IntegrityError:
            raise SessionConflict("IntegrityError") from None
        except sqlite3.Error as e:
            raise SessionStoreError(type(e).__name__) from None

    # ---- create ----
    def issue(self, kind: str, *, ttl_s: float, pin_ok_at: float | None = None) -> Session:
        """Create a session in state 'issued'. The identity and ref are random and opaque."""
        if kind not in KINDS:
            raise ValueError("unknown session kind")
        if ttl_s <= 0:
            raise ValueError("ttl_s must be positive")
        now = self._clock()
        ref = secrets.token_hex(16)
        identity = "c" + secrets.token_hex(11)
        assert IDENTITY_RE.fullmatch(identity)
        self._run(f"INSERT INTO sessions(ref, identity, kind, state, created_at, expires_at, pin_ok_at) "
                  f"VALUES(?,?,?,'issued',?,?,?)", (ref, identity, kind, now, now + ttl_s, pin_ok_at))
        got = self.get(ref)
        assert got is not None
        return got

    # ---- read ----
    def get(self, ref: str) -> Session | None:
        if not isinstance(ref, str) or not ref:
            return None
        try:
            c = self._conn()
            try:
                row = c.execute(f"SELECT {_COLUMNS} FROM sessions WHERE ref=?", (ref,)).fetchone()
            finally:
                c.close()
        except sqlite3.Error as e:
            raise SessionStoreError(type(e).__name__) from None
        return Session(*row) if row else None

    def get_by_call_sid(self, call_sid: str) -> Session | None:
        """Look up the session a Twilio call belongs to (used by the connect-action and status callbacks)."""
        if not isinstance(call_sid, str) or not call_sid:
            return None
        try:
            c = self._conn()
            try:
                row = c.execute(f"SELECT {_COLUMNS} FROM sessions WHERE call_sid=?", (call_sid,)).fetchone()
            finally:
                c.close()
        except sqlite3.Error as e:
            raise SessionStoreError(type(e).__name__) from None
        return Session(*row) if row else None

    def count_active(self) -> int:
        try:
            c = self._conn()
            try:
                return c.execute("SELECT COUNT(*) FROM sessions WHERE state IN ('connecting','active')").fetchone()[0]
            finally:
                c.close()
        except sqlite3.Error as e:
            raise SessionStoreError(type(e).__name__) from None

    # ---- transitions (each is one atomic conditional UPDATE; True only if this caller won) ----
    def mark_connecting(self, ref: str, identity: str, call_sid: str) -> bool:
        """Voice webhook: issued -> connecting, once, for the matching identity, before expiry (R1.4)."""
        if not call_sid:
            return False
        try:
            return self._run("UPDATE sessions SET state='connecting', call_sid=? "
                             "WHERE ref=? AND identity=? AND state='issued' AND expires_at>?",
                             (call_sid, ref, identity, self._clock())) == 1
        except SessionConflict:  # call_sid already used by another session
            return False

    def mark_active(self, ref: str, call_sid: str) -> bool:
        """Relay setup: connecting -> active, only for the call_sid recorded at the webhook (R1.5)."""
        return self._run("UPDATE sessions SET state='active', started_at=? "
                         "WHERE ref=? AND state='connecting' AND call_sid=?",
                         (self._clock(), ref, call_sid)) == 1

    def is_active_call(self, ref: str, call_sid: str) -> bool:
        """Relay reconnect check: the record must be active with the same call_sid."""
        s = self.get(ref)
        return bool(s and s.state == "active" and s.call_sid == call_sid)

    def end(self, ref: str, cause: str) -> bool:
        """Any non-ended state -> ended. Idempotent: a second call returns False and changes nothing."""
        if cause not in END_CAUSES:
            raise ValueError("unknown end cause")
        return self._run("UPDATE sessions SET state='ended', ended_at=?, end_cause=? "
                         "WHERE ref=? AND state!='ended'", (self._clock(), cause, ref)) == 1
