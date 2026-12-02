"""Task 2.1: session records and atomic transitions (R1.4, R1.6). Temp stores only."""
import sqlite3
import threading

import pytest

from server import sessions as S
from server.tokens import IDENTITY_RE


class Clock:
    def __init__(self, t=1_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return S.SessionStore(tmp_path / "sessions.db", clock=clock)


def test_issue_creates_issued_record_with_opaque_identity(store, clock):
    s = store.issue("judge_twilio", ttl_s=120)
    assert s.state == "issued" and s.kind == "judge_twilio"
    assert IDENTITY_RE.fullmatch(s.identity)
    assert s.expires_at == clock.t + 120
    assert s.call_sid is None and s.ended_at is None
    assert store.issue("judge_twilio", ttl_s=120).identity != s.identity


def test_issue_validates_inputs(store):
    with pytest.raises(ValueError):
        store.issue("parent", ttl_s=120)
    with pytest.raises(ValueError):
        store.issue("judge_twilio", ttl_s=0)


def test_store_uses_wal(store, tmp_path):
    c = sqlite3.connect(tmp_path / "sessions.db", isolation_level=None)
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    c.close()


def test_full_lifecycle(store, clock):
    s = store.issue("author_test", ttl_s=120)
    assert store.mark_connecting(s.ref, s.identity, "CA1")
    assert store.get(s.ref).state == "connecting"
    assert store.mark_active(s.ref, "CA1")
    assert store.is_active_call(s.ref, "CA1")
    assert not store.is_active_call(s.ref, "CA2")
    clock.t += 30
    assert store.end(s.ref, "hangup")
    done = store.get(s.ref)
    assert done.state == "ended" and done.end_cause == "hangup" and done.ended_at == clock.t
    assert done.started_at is not None


@pytest.mark.parametrize("what", ["unknown_ref", "wrong_identity", "reused", "expired", "ended", "empty_sid"])
def test_connecting_refuses(store, clock, what):
    s = store.issue("judge_twilio", ttl_s=120)
    ref, ident, sid = s.ref, s.identity, "CA1"
    if what == "unknown_ref":
        ref = "0" * 32
    elif what == "wrong_identity":
        ident = "c" + "0" * 22
    elif what == "reused":
        assert store.mark_connecting(s.ref, s.identity, "CA0")
    elif what == "expired":
        clock.t += 121
    elif what == "ended":
        store.end(s.ref, "refused")
    elif what == "empty_sid":
        sid = ""
    assert store.mark_connecting(ref, ident, sid) is False
    assert store.get(s.ref).state in {"issued", "connecting", "ended"}


def test_one_call_per_session_and_unique_call_sid(store):
    a = store.issue("judge_twilio", ttl_s=120)
    b = store.issue("judge_twilio", ttl_s=120)
    assert store.mark_connecting(a.ref, a.identity, "CA1")
    assert not store.mark_connecting(a.ref, a.identity, "CA2")  # second call on same session
    assert not store.mark_connecting(b.ref, b.identity, "CA1")  # call_sid already bound elsewhere
    assert store.get(b.ref).state == "issued"


def test_active_requires_matching_call_sid_and_connecting_state(store):
    s = store.issue("judge_twilio", ttl_s=120)
    assert not store.mark_active(s.ref, "CA1")  # still issued
    store.mark_connecting(s.ref, s.identity, "CA1")
    assert not store.mark_active(s.ref, "CA9")  # wrong call
    assert store.mark_active(s.ref, "CA1")
    assert not store.mark_active(s.ref, "CA1")  # not twice


def test_ended_never_reopens(store, tmp_path):
    s = store.issue("judge_twilio", ttl_s=120)
    store.mark_connecting(s.ref, s.identity, "CA1")
    store.mark_active(s.ref, "CA1")
    store.end(s.ref, "dropped")
    assert not store.mark_connecting(s.ref, s.identity, "CA2")
    assert not store.mark_active(s.ref, "CA1")
    assert not store.end(s.ref, "hangup")  # idempotent, and the first cause stays
    assert store.get(s.ref).end_cause == "dropped"
    # Even a raw SQL write cannot reopen it: the database trigger refuses.
    c = sqlite3.connect(tmp_path / "sessions.db", isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE sessions SET state='issued' WHERE ref=?", (s.ref,))
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE sessions SET end_cause='hangup' WHERE ref=?", (s.ref,))
    c.close()
    assert store.get(s.ref).state == "ended"


def test_raw_writes_cannot_skip_or_reverse_states(store, tmp_path):
    s = store.issue("judge_twilio", ttl_s=120)
    c = sqlite3.connect(tmp_path / "sessions.db", isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE sessions SET state='active' WHERE ref=?", (s.ref,))  # skips connecting
    store.mark_connecting(s.ref, s.identity, "CA1")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE sessions SET state='issued' WHERE ref=?", (s.ref,))  # backwards
    c.close()


def test_end_cause_is_an_enum(store):
    s = store.issue("judge_twilio", ttl_s=120)
    with pytest.raises(ValueError):
        store.end(s.ref, "the child said something sad")
    assert store.get(s.ref).state == "issued"


def test_end_works_from_every_live_state(store):
    for steps in (0, 1, 2):
        s = store.issue("judge_twilio", ttl_s=120)
        if steps >= 1:
            store.mark_connecting(s.ref, s.identity, f"CA{steps}")
        if steps >= 2:
            store.mark_active(s.ref, f"CA{steps}")
        assert store.end(s.ref, "goodbye")


def test_concurrent_connect_has_exactly_one_winner(store):
    s = store.issue("judge_twilio", ttl_s=120)
    wins, barrier = [], threading.Barrier(8)

    def go(i):
        barrier.wait()
        wins.append(store.mark_connecting(s.ref, s.identity, f"CA{i}"))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert wins.count(True) == 1
    assert store.get(s.ref).state == "connecting"


def test_count_active(store):
    a = store.issue("judge_twilio", ttl_s=120)
    store.issue("judge_twilio", ttl_s=120)
    assert store.count_active() == 0
    store.mark_connecting(a.ref, a.identity, "CA1")
    assert store.count_active() == 1
    store.end(a.ref, "hangup")
    assert store.count_active() == 0


def test_get_handles_bad_refs(store):
    assert store.get("") is None
    assert store.get(None) is None
    assert store.get("nope") is None


def test_unreadable_store_fails_closed(tmp_path):
    bad = tmp_path / "sessions.db"
    bad.write_bytes(b"this is not a sqlite database" * 50)
    with pytest.raises(S.SessionStoreError):
        S.SessionStore(bad)


def test_store_that_becomes_unreadable_refuses(tmp_path, clock):
    path = tmp_path / "s.db"
    st = S.SessionStore(path, clock=clock)
    s = st.issue("judge_twilio", ttl_s=120)
    for suffix in ("", "-wal", "-shm"):
        try:
            (tmp_path / f"s.db{suffix}").unlink()
        except FileNotFoundError:
            pass
    path.mkdir()  # a directory where the file was: cannot be opened as a database
    with pytest.raises(S.SessionStoreError):
        st.get(s.ref)
    with pytest.raises(S.SessionStoreError):
        st.mark_connecting(s.ref, s.identity, "CA1")


def test_errors_carry_no_content(tmp_path):
    bad = tmp_path / "x.db"
    bad.write_bytes(b"secret-looking-content" * 100)
    with pytest.raises(S.SessionStoreError) as e:
        S.SessionStore(bad)
    assert "secret-looking-content" not in str(e.value) and str(tmp_path) not in str(e.value)


@pytest.mark.parametrize("kind", ["judge_twilio", "judge_kiroween", "author_test"])
def test_each_login_has_its_own_session_kind(store, kind):
    assert store.issue(kind, ttl_s=60).kind == kind


@pytest.mark.parametrize("kind", ["judge", "judge_other", "", None])
def test_other_kinds_are_refused(store, kind):
    with pytest.raises(ValueError):
        store.issue(kind, ttl_s=60)


def test_database_refuses_an_unknown_kind_too(store, tmp_path):
    c = sqlite3.connect(tmp_path / "sessions.db", isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO sessions(ref,identity,kind,state,created_at,expires_at) "
                  "VALUES('r','i','judge','issued',0,1)")
    c.close()
