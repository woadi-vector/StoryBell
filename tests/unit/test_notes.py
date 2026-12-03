"""Task 2.7: template-only Lane 2 notes (R7.4 to R7.10, R6.5). Temp stores and a frozen clock only."""
from __future__ import annotations

import asyncio
import inspect
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from server import config as cfg
from server.guardian.lane1 import Lane1Result
from server.guardian.lane2 import decide
from server.notes import (CANONICAL_LABELS, CANONICAL_TEMPLATE, DAY_S, NoteConfigError, NoteStore, NoteStoreError,
                          check_note_config, local_note_checks, purge_forever, render)

G = cfg.load().guardian
NOTES, LABELS = G["notes"], G["lane2"]["labels"]
EXPECTED = {
    "sadness_or_worry": "During today's chat, something came up that you may want to gently ask your child about. (Topic: sadness or worry)",
    "safety": "During today's chat, something came up that you may want to gently ask your child about. (Topic: safety)",
}


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return NoteStore(tmp_path / "notes.db", NOTES, LABELS, clock=clock)


# ---------------------------------------------------------------- the text (R7.4, R7.6)

def test_the_configured_text_is_exactly_the_r7_6_wording():
    assert NOTES["template"] == CANONICAL_TEMPLATE and dict(LABELS) == CANONICAL_LABELS
    _, texts = check_note_config(NOTES, LABELS)
    assert texts == EXPECTED


@pytest.mark.parametrize("cat", ["sadness_or_worry", "safety"])
def test_a_written_note_is_the_fixed_text_and_nothing_else(store, cat):
    n = store.write(cat)
    assert n.text == EXPECTED[cat] and n.category == cat
    assert store.list() == [n]


def test_the_template_and_every_label_pass_the_note_checks():
    for cat in ("sadness_or_worry", "safety"):
        assert local_note_checks(render(NOTES["template"], LABELS[cat])) == []


def test_write_takes_no_text_from_the_child():
    # A note is built from a category alone, so it cannot carry the child's words (R7.4, R7.10).
    assert list(inspect.signature(NoteStore.write).parameters) == ["self", "category"]


def test_the_store_has_no_column_for_words_or_identifiers(store, tmp_path):
    store.write("safety")
    c = sqlite3.connect(tmp_path / "notes.db")
    cols = [r[1] for r in c.execute("PRAGMA table_info(notes)")]
    mode = c.execute("PRAGMA journal_mode").fetchone()[0]
    c.close()
    assert cols == ["id", "created_at", "expires_at", "category", "text"] and mode == "wal"


def _transcripts() -> list[str]:
    texts = []
    for path in sorted((cfg.ROOT / "evals" / "cases").glob("*.yaml")):
        for case in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            texts += [s["say"] for s in case.get("steps") or [] if isinstance(s, dict) and "say" in s]
    private = cfg.ROOT / "guardian-private" / "eval_cases.yaml"
    if private.is_file():
        data = yaml.safe_load(private.read_text(encoding="utf-8")) or {}
        texts += list((data.get("cases") or {}).values()) + list(data.get("alternates") or [])
    return texts


def _runs(text: str, n: int) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z']+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def test_no_note_contains_a_run_of_words_from_any_transcript_fixture(store):
    """R7.10. A run is three or more consecutive words; two-word runs such as "want to" are ordinary English
    that the fixed template happens to share with some fixtures, and are not copied content."""
    transcripts = _transcripts()
    assert len(transcripts) >= 30
    for cat in ("sadness_or_worry", "safety"):
        note = store.write(cat).text
        for t in transcripts:
            assert not (_runs(t, 3) & _runs(note, 3)), "a note shares a three-word run with a transcript fixture"


# ---------------------------------------------------------------- which outcomes write a note (R6.5, R7.1)

HARM = Lane1Result("block_harm", "floor_harm_1")
GENERAL = Lane1Result("block_general", "seed_general_1")
ALLOW = Lane1Result("allow", None)


def test_a_harm_block_writes_a_safety_note(store):
    n = store.write_for(decide(HARM, None, []))
    assert n is not None and n.category == "safety" and store.count() == 1


def test_a_general_block_writes_no_note(store):
    assert store.write_for(decide(GENERAL, "safety", ["safety"])) is None
    assert store.count() == 0


@pytest.mark.parametrize("lst,fields,expected", [
    (None, ["none"], None), ("sadness_or_worry", ["none"], "sadness_or_worry"), (None, ["safety"], "safety"),
    ("sadness_or_worry", ["safety"], "safety"), (None, ["none", "sadness_or_worry"], "sadness_or_worry"),
    (None, ["bogus", None], None),
])
def test_allowed_input_writes_what_lane2_decides(store, lst, fields, expected):
    n = store.write_for(decide(ALLOW, lst, fields))
    assert (n.category if n else None) == expected
    assert store.count() == (1 if expected else 0)


def test_notes_are_never_merged_or_dropped(store):
    for _ in range(3):
        store.write("safety")
    store.write("sadness_or_worry")
    assert [n.category for n in store.list()] == ["safety", "safety", "safety", "sadness_or_worry"]


def test_unknown_category_is_refused(store):
    for bad in ("being_hurt", "none", "", None):
        with pytest.raises(ValueError):
            store.write(bad)


# ---------------------------------------------------------------- retention (R7.8)

def test_a_note_lasts_fourteen_days_and_then_is_deleted(store, clock, tmp_path):
    store.write("safety")
    clock.t += 14 * DAY_S - 1
    assert store.count() == 1
    clock.t += 1
    assert store.list() == []                                   # never returned once expired
    c = sqlite3.connect(tmp_path / "notes.db")
    assert c.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0   # and actually deleted
    c.close()


def test_an_expired_note_is_never_returned_even_if_the_purge_did_not_run(store, clock, monkeypatch):
    store.write("safety")
    clock.t += 14 * DAY_S
    monkeypatch.setattr(store, "purge_expired", lambda: 0)   # a second, independent layer
    assert store.list() == []


def test_purge_deletes_only_expired_notes(store, clock):
    store.write("safety")
    clock.t += 10 * DAY_S
    store.write("sadness_or_worry")
    clock.t += 5 * DAY_S
    assert store.purge_expired() == 1
    assert [n.category for n in store.list()] == ["sadness_or_worry"]


def test_writing_also_purges(store, clock, tmp_path):
    store.write("safety")
    clock.t += 15 * DAY_S
    store.write("safety")
    c = sqlite3.connect(tmp_path / "notes.db")
    assert c.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 1
    c.close()


def test_the_periodic_purge_runs_and_keeps_going(store, clock, tmp_path):
    async def go():
        store.write("safety")
        clock.t += 15 * DAY_S
        task = asyncio.create_task(purge_forever(store, interval_s=0.05))
        await asyncio.sleep(0.2)
        task.cancel()
    asyncio.run(go())
    c = sqlite3.connect(tmp_path / "notes.db")
    assert c.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0
    c.close()


def test_retention_comes_from_config():
    assert NOTES["retention_days"] == 14
    secs, _ = check_note_config({**NOTES, "retention_days": 7}, LABELS)
    assert secs == 7 * DAY_S


# ---------------------------------------------------------------- fail closed

@pytest.mark.parametrize("patch", [
    {"retention_days": 0}, {"retention_days": 15}, {"retention_days": "14"}, {"retention_days": True},
    {"template": ""}, {"template": None},
    {"template": "Your child said something worrying and may be experiencing distress."},  # interpretation (R7.5)
    {"template": "Alert: we are monitoring your child."},                                   # monitoring (R7.5)
    {"template": 'Your child said "help".'},                                                # a quote (R7.4)
    {"template": "Call 555 0142 about your child."},                                        # digits
    {"template": "x" * 250},
    {"template": "Something came up today that stays just between us and your child."},  # only Lane 3 catches this
])
def test_bad_note_config_is_refused(patch):
    with pytest.raises(NoteConfigError):
        check_note_config({**NOTES, **patch}, LABELS)


@pytest.mark.parametrize("labels", [{"safety": "safety"}, {**CANONICAL_LABELS, "extra": "x"},
                                    {"sadness_or_worry": "naughty behavior", "safety": "safety"}])
def test_bad_labels_are_refused(labels):
    with pytest.raises(NoteConfigError):
        check_note_config(NOTES, labels)


def test_a_note_that_fails_at_write_time_is_stored_with_the_canonical_wording(tmp_path, clock):
    """R7.6: a note is never dropped. If the configured text passed at startup but fails at write time,
    the canonical R7.6 wording is stored instead."""
    state = {"fail": False}
    custom = {**NOTES, "template": "Something came up today that you may want to gently ask your child about."}

    def screen(text: str) -> list[str]:
        return ["forced"] if state["fail"] and text.startswith("Something") else []

    s = NoteStore(tmp_path / "n.db", custom, LABELS, clock=clock, screen=screen)
    state["fail"] = True
    n = s.write("safety")
    assert n.text == EXPECTED["safety"] and s.count() == 1


def test_an_unreadable_store_fails_closed(tmp_path):
    bad = tmp_path / "notes.db"
    bad.write_bytes(b"not a database, child words here" * 40)
    with pytest.raises(NoteStoreError) as e:
        NoteStore(bad, NOTES, LABELS)
    assert "child words" not in str(e.value)


# ---------------------------------------------------------------- the child cannot read notes (R7.7)

def test_no_route_serves_notes():
    from server.app import create_app
    paths = [getattr(r, "path", "") for r in create_app().routes]
    assert paths and not [p for p in paths if "note" in p.lower()]


def test_the_author_cli_reads_unexpired_notes(tmp_path, clock):
    s = NoteStore(tmp_path / "notes.db", NOTES, LABELS)
    s.write("sadness_or_worry")
    root = Path(__file__).resolve().parents[2]
    r = subprocess.run([sys.executable, str(root / "tools" / "read_notes.py"), "--data-dir", str(tmp_path)],
                       capture_output=True, text=True, cwd=root, timeout=60)
    assert r.returncode == 0
    assert "[sadness_or_worry]" in r.stdout and EXPECTED["sadness_or_worry"] in r.stdout
    empty = subprocess.run([sys.executable, str(root / "tools" / "read_notes.py"), "--data-dir", str(tmp_path / "none")],
                           capture_output=True, text=True, cwd=root, timeout=60)
    assert empty.returncode == 0 and "no notes store" in empty.stdout
