"""Author decision 2026-12-03: a note write that fails during a Turn is retried once; if it still fails, the
session ends through the goodbye path and a content-free alert reaches the author through /alertz.

Local only: a real uvicorn on 127.0.0.1, the mock ConversationRelay, a temp data dir. MOCK."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from server.guardian.lane2 import Lane2Decision
from server.notes import NoteStoreError
from tests.isolation.test_twilio_endpoints import Env, run, running, wait_for

TOKEN = "alert-token-for-tests-only"
SAFETY = Lane2Decision("safety", "list")


@pytest.fixture(autouse=True)
def strict_logs(monkeypatch):
    monkeypatch.setenv("HFC_LOG_STRICT", "1")


class FlakyNotes:
    """A note store that fails the first `fails` writes, then writes."""

    def __init__(self, fails: int):
        self.fails, self.attempts, self.written = fails, 0, []

    def write_for(self, decision):
        self.attempts += 1
        if self.attempts <= self.fails:
            raise NoteStoreError("OperationalError")
        self.written.append(decision.category)
        return object()


def on_server_loop(env: Env, ref: str, coro_fn):
    """Run a coroutine on the server's own event loop (the relay socket belongs to it)."""
    live = env.state.registry.get(ref)
    return asyncio.run_coroutine_threadsafe(coro_fn(live), live.turn._loop).result(timeout=10)


async def alertz(env: Env, token: str | None = TOKEN) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(base_url=env.base, timeout=5) as c:
        return await c.get("/alertz", headers=headers)


def test_both_writes_fail_goodbye_end_session_ended_and_alert():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        assert (await alertz(env)).status_code == 200
        notes = FlakyNotes(fails=2)
        env.state._notes = notes
        ok = await asyncio.to_thread(on_server_loop, env, s.ref, lambda live: env.state.write_note_for_turn(live, SAFETY))
        assert ok is False and notes.attempts == 2                          # retried once, then gave up
        got = await relay.drain(quiet=0.5)
        assert [m["type"] for m in got] == ["play", "end"]
        assert got[0]["source"].endswith("/goodbye_error__1.mp3")                 # the goodbye for this cause (2.9)
        assert json.loads(got[1]["handoffData"]) == {"cause": "error"}
        rec = env.store.get(s.ref)
        assert (rec.state, rec.end_cause) == ("ended", "error")
        r = await alertz(env)
        assert r.status_code == 503
        body = r.json()
        assert body["alerts"] == 1 and set(body["latest"]) == {"event", "ts"}
        assert body["latest"]["event"] == "note_write_failed"
        raw = (env.state.settings.data_dir / "alerts.jsonl").read_text(encoding="utf-8")
        assert s.ref not in raw and s.identity not in raw and "safety" not in raw      # content-free
        assert set(json.loads(raw.splitlines()[0])) == {"event", "ts"}
        relay.assert_no_violations()

    with running(alert_token=TOKEN) as env:
        run(go(env))


def test_a_retry_that_succeeds_keeps_the_call_going_with_no_alert():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        notes = FlakyNotes(fails=1)
        env.state._notes = notes
        ok = await asyncio.to_thread(on_server_loop, env, s.ref, lambda live: env.state.write_note_for_turn(live, SAFETY))
        assert ok is True and notes.attempts == 2 and notes.written == ["safety"]
        assert await relay.drain(quiet=0.4) == []
        assert env.store.get(s.ref).state == "active"
        assert (await alertz(env)).status_code == 200

    with running(alert_token=TOKEN) as env:
        run(go(env))


def test_no_note_due_means_no_write_at_all():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        notes = FlakyNotes(fails=5)
        env.state._notes = notes
        ok = await asyncio.to_thread(on_server_loop, env, s.ref,
                                     lambda live: env.state.write_note_for_turn(live, Lane2Decision(None, "none")))
        assert ok is True and notes.attempts == 0

    with running(alert_token=TOKEN) as env:
        run(go(env))


def test_a_real_note_is_written_when_the_store_works():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        ok = await asyncio.to_thread(on_server_loop, env, s.ref, lambda live: env.state.write_note_for_turn(live, SAFETY))
        assert ok is True and [n.category for n in env.state.notes().list()] == ["safety"]

    with running(alert_token=TOKEN) as env:
        run(go(env))


@pytest.mark.parametrize("token", [None, "wrong-token", ""])
def test_alertz_is_hidden_without_the_token(token):
    async def go(env: Env):
        env.state.alerts().record("note_write_failed")
        r = await alertz(env, token)
        assert r.status_code == 404 and "note" not in r.text

    with running(alert_token=TOKEN) as env:
        run(go(env))


def test_alertz_is_hidden_when_no_token_is_configured():
    async def go(env: Env):
        env.state.alerts().record("note_write_failed")
        assert (await alertz(env)).status_code == 404

    with running() as env:
        run(go(env))


def test_alerts_only_accept_known_events_and_can_be_cleared(tmp_path):
    from server.alerts import AlertLog
    log = AlertLog(tmp_path / "alerts.jsonl", clock=lambda: 1_800_000_000)
    with pytest.raises(ValueError):
        log.record("child said something")
    e = log.record("note_write_failed")
    assert e == {"event": "note_write_failed", "ts": "2027-01-15T08:00:00Z"}
    assert log.list() == [e] and log.clear() == 1 and log.list() == []


def test_healthz_stays_ok_while_an_alert_is_recorded():
    async def go(env: Env):
        env.state.alerts().record("note_write_failed")
        async with httpx.AsyncClient(base_url=env.base, timeout=5) as c:
            assert (await c.get("/healthz")).status_code == 200   # an alert never restarts the machine

    with running(alert_token=TOKEN) as env:
        run(go(env))
