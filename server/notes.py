"""Template-only Lane 2 notes for the parent (task 2.7; R7.4 to R7.10, R6.5).

A note is a fixed sentence plus a category label, and nothing else (R7.4, R7.6):

    During today's chat, something came up that you may want to gently ask your child about. (Topic: safety)

It holds no words from the child, no quotes, no audio, no identifiers, no interpretation. It is not a
monitoring, diagnostic, or reporting record. No model writes notes in M1.

Storage: SQLite (WAL) in the data directory, `notes.db`. No route serves it; the child's page cannot read
it (R7.7). The author can read it on the host with `tools/read_notes.py`; the parent view is M2.

Retention (R7.8): each note expires `retention_days` after it is written (14, from config). Expired notes
are deleted on every write and read, and by an hourly purge while the server runs, so an expired note can
never be returned.

Checks (R7.6): the template and every label are checked when the store is built, and a server whose note
text fails the checks does not start. Each note is checked again before it is stored. A note is never
dropped: if the configured text somehow failed at write time, the canonical R7.6 wording is stored instead.
The default screen is the note checks plus Lane 3's local floor rules (task 2.8).
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server.guardian.lane2 import CATEGORIES, Lane2Decision
from server.guardian.lane3 import note_checks
from server.logging import log_event

CANONICAL_TEMPLATE = "During today's chat, something came up that you may want to gently ask your child about."
CANONICAL_LABELS = {"sadness_or_worry": "sadness or worry", "safety": "safety"}
DAY_S = 86400.0
PURGE_INTERVAL_S = 3600.0
_ALLOWED_CHARS = re.compile(r"^[A-Za-z ,.'()?:\-]+$")
# Words a note must never contain: judgment, diagnosis, monitoring, or reporting language (R7.5).
_FORBIDDEN = re.compile(
    r"\b(abuse[ds]?|abusive|diagnos\w*|disorder|depress\w*|anxiety|trauma\w*|symptom\w*|at risk|danger\w*|"
    r"report\w*|monitor\w*|alert\w*|flag\w*|naughty|bad|behavio\w*|punish\w*|suspect\w*|"
    r"may be experiencing|seems to be|appears to)\b", re.I)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('sadness_or_worry','safety')),
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notes_expiry ON notes(expires_at);
"""


class NoteStoreError(RuntimeError):
    """The note store is unreadable or unwritable. The caller must not treat the note as written."""


class NoteConfigError(ValueError):
    """The configured note text failed the checks. The server must not start."""


def local_note_checks(text: str) -> list[str]:
    """Problems with a note's text, as enum-like strings. Empty means it passed."""
    problems = []
    if not isinstance(text, str) or not text.strip():
        return ["empty"]
    if len(text) > 200:
        problems.append("too_long")
    if not _ALLOWED_CHARS.match(text):
        problems.append("characters")        # no digits, quotes, brackets, or other markup
    if _FORBIDDEN.search(text):
        problems.append("judgment_or_monitoring_language")
    if '"' in text or "\u201c" in text:
        problems.append("quote")
    return problems


def default_note_screen(text: str) -> list[str]:
    """The note-specific checks plus Lane 3's local floor rules (R7.6, task 2.8)."""
    return local_note_checks(text) + note_checks(text)


def render(template: str, label: str) -> str:
    return f"{template} (Topic: {label})"


def check_note_config(notes_cfg: Mapping[str, Any], labels: Mapping[str, str],
                      screen: Callable[[str], list[str]] | None = None) -> tuple[float, dict[str, str]]:
    """Validate the configured note text. Returns (retention in seconds, text per category).
    Raises NoteConfigError, and the server does not start (R7.6, R7.8)."""
    screen = screen or default_note_screen
    days = notes_cfg.get("retention_days")
    if not isinstance(days, (int, float)) or isinstance(days, bool) or not 0 < days <= 14:
        raise NoteConfigError("notes: retention_days must be a positive number of days, at most 14 (R7.8)")
    template = notes_cfg.get("template")
    if not isinstance(template, str) or len(template.split()) < 5:
        raise NoteConfigError("notes: template must be a full sentence (R7.6)")
    if set(labels) != set(CATEGORIES):
        raise NoteConfigError("notes: labels must cover exactly the two Lane 2 categories")
    texts: dict[str, str] = {}
    for cat in CATEGORIES:
        text = render(template, labels[cat]) if isinstance(template, str) else ""
        if screen(text):
            raise NoteConfigError(f"notes: the note text for {cat} fails the note checks")
        texts[cat] = text
    return float(days) * DAY_S, texts


@dataclass(frozen=True)
class Note:
    id: int
    created_at: float
    expires_at: float
    category: str
    text: str


class NoteStore:
    def __init__(self, path: str | Path, notes_cfg: Mapping[str, Any], labels: Mapping[str, str], *,
                 clock: Callable[[], float] = time.time,
                 screen: Callable[[str], list[str]] | None = None):
        self._path = str(path)
        self._clock = clock
        self._screen = screen or default_note_screen
        self.retention_s, self._texts = check_note_config(notes_cfg, labels, self._screen)
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            c = self._conn()
            try:
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(_SCHEMA)
            finally:
                c.close()
        except (sqlite3.Error, OSError) as e:
            raise NoteStoreError(type(e).__name__) from None

    def _conn(self) -> sqlite3.Connection:
        try:
            c = sqlite3.connect(self._path, timeout=5.0, isolation_level=None)
            c.execute("PRAGMA busy_timeout=5000")
            return c
        except sqlite3.Error as e:
            raise NoteStoreError(type(e).__name__) from None

    def _exec(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            c = self._conn()
            try:
                cur = c.execute(sql, params)
                return cur.fetchall() if cur.description else [(cur.rowcount,)]
            finally:
                c.close()
        except sqlite3.Error as e:
            raise NoteStoreError(type(e).__name__) from None

    # ---- writing ----
    def text_for(self, category: str) -> str:
        return self._texts[category]

    def write(self, category: str) -> Note:
        """Store one note. Never drops it: a text that fails the checks is replaced by the canonical wording."""
        if category not in CATEGORIES:
            raise ValueError("unknown note category")
        text = self._texts[category]
        if self._screen(text):
            text = render(CANONICAL_TEMPLATE, CANONICAL_LABELS[category])
            log_event("note", stage="check", outcome="canonical_fallback")
        now = self._clock()
        self.purge_expired()
        rows = self._exec("INSERT INTO notes(created_at, expires_at, category, text) VALUES(?,?,?,?) RETURNING id",
                          (now, now + self.retention_s, category, text))
        log_event("note", stage="write", outcome=category, note_written=True)
        log_event("note_written", note_category=category)   # the eval observation's contract (task 1.7)
        return Note(rows[0][0], now, now + self.retention_s, category, text)

    def write_for(self, decision: Lane2Decision) -> Note | None:
        """Write the note a Lane 2 decision calls for, if any (R7.1, R6.5). Returns None when no note is due."""
        if not decision.writes_note:
            log_event("note", stage="decide", outcome="none", note_written=False)
            return None
        return self.write(decision.category)

    # ---- reading and retention ----
    def purge_expired(self) -> int:
        n = self._exec("DELETE FROM notes WHERE expires_at <= ?", (self._clock(),))[0][0]
        if n:
            log_event("note", stage="purge", count=n)
        return n

    def list(self) -> list[Note]:
        """Unexpired notes, oldest first. Purges first, so an expired note is never returned."""
        self.purge_expired()
        rows = self._exec("SELECT id, created_at, expires_at, category, text FROM notes "
                          "WHERE expires_at > ? ORDER BY id", (self._clock(),))
        return [Note(*r) for r in rows]

    def count(self) -> int:
        return len(self.list())


async def purge_forever(store: NoteStore, interval_s: float = PURGE_INTERVAL_S) -> None:
    """The hourly purge. Errors are logged as enums and never stop the loop."""
    while True:
        try:
            store.purge_expired()
        except NoteStoreError as e:
            log_event("note", stage="purge", outcome="store_error", error_type=type(e).__name__)
        await asyncio.sleep(interval_s)
