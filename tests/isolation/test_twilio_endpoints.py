"""Task 2.3: signed webhooks, the relay handshake, and session isolation (design section 5, tests 1 to 5).

Everything is local: a real uvicorn on 127.0.0.1, the mock ConversationRelay, fake credentials, and a
temp data directory. No Twilio call is made. Results are MOCK.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import websockets

from server import sessions as S
from server.app import create_app
from server.relay import _dispatch
from server.state import AppState, LiveSession, RelayHandlers
from tests.harness import serve
from tests.mock_relay import TEST_AUTH_TOKEN, MockRelay, TwilioHttp, sign

PUBLIC = "https://hfc.test"
CLIP = "https://assets.hfc.test/clips/santa/v1"
GOODBYE = CLIP + "/goodbye.mp3"


def sid() -> str:
    return "CA" + os.urandom(16).hex()


@dataclass
class Env:
    base: str
    ws_base: str
    app: Any
    store: S.SessionStore
    twilio: TwilioHttp
    turns: list[str]
    empties: list[int]

    def turn(self, ref: str):
        return self.state.registry.get(ref).turn

    @property
    def state(self) -> AppState:
        return self.app.state.hfc

    def relay(self, **kw) -> MockRelay:
        kw.setdefault("signed_url", "wss://hfc.test/relay")
        return MockRelay(ws_url=f"{self.ws_base}/relay", **kw)

    def new_session(self, ttl_s: float = 120.0, kind: str = "judge_twilio") -> S.Session:
        return self.store.issue(kind, ttl_s=ttl_s)

    async def call_voice(self, s: S.Session, call_sid: str | None = None) -> tuple[httpx.Response, str]:
        call_sid = call_sid or sid()
        return await self.twilio.voice(identity=s.identity, session_ref=s.ref, call_sid=call_sid), call_sid

    async def active(self, s: S.Session) -> tuple[MockRelay, str]:
        """Drive a session to 'active' with a connected relay socket. Returns the socket and the call sid."""
        r, call_sid = await self.call_voice(s)
        assert r.status_code == 200 and "<ConversationRelay" in r.text
        relay = self.relay()
        await relay.connect()
        await relay.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity)
        await wait_for(lambda: self.store.get(s.ref).state == "active")
        return relay, call_sid


async def wait_for(pred, timeout: float = 3.0) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached in time")


@contextlib.contextmanager
def running(*, auth_token: str | None = TEST_AUTH_TOKEN, **extra):
    turns: list[str] = []
    empties: list[int] = []

    async def on_turn(live: LiveSession, text: str) -> None:
        turns.append(text)

    async def on_empty_turn(live: LiveSession) -> None:
        empties.append(1)

    with tempfile.TemporaryDirectory(prefix="hfc-t23-", ignore_cleanup_errors=True) as tmp:
        deps = SimpleNamespace(auth_token=auth_token, public_base=PUBLIC, data_dir=Path(tmp), clip_base=CLIP,
                               author_test_secret="eval-author-secret-not-real", extra=extra)
        app = create_app(deps, relay_handlers=RelayHandlers(on_turn=on_turn, on_empty_turn=on_empty_turn))
        store = S.SessionStore(Path(tmp) / "sessions.db")
        with serve(app) as base:
            yield Env(base, base.replace("http://", "ws://"), app, store,
                      TwilioHttp(base_url=base, public_base=PUBLIC), turns, empties)


@pytest.fixture(autouse=True)
def strict_logs(monkeypatch):
    monkeypatch.setenv("HFC_LOG_STRICT", "1")  # a log call outside the allowlist raises


def run(coro):
    return asyncio.run(coro)


def tags(xml: str) -> list[str]:
    return [e.tag for e in ET.fromstring(xml).iter()]


def is_goodbye_twiml(text: str) -> bool:
    t = tags(text)
    return t == ["Response", "Play", "Hangup"] and ET.fromstring(text).find("Play").text == GOODBYE


async def expect_refused(relay: MockRelay) -> None:
    """The goodbye path: a `play` of the goodbye clip, then `end`, then the socket closes."""
    got = await relay.drain(quiet=0.4)
    assert [m["type"] for m in got] == ["play", "end"], got
    assert got[0]["source"] == GOODBYE
    await wait_for(lambda: relay.closed_by_server)
    relay.assert_no_violations()


# ---------------------------------------------------------------- 1. signatures

@pytest.mark.parametrize("path", ["/twilio/voice", "/twilio/connect-action", "/twilio/status"])
def test_1_webhooks_reject_bad_or_missing_signatures(path):
    async def go(env: Env):
        s = env.new_session()
        params = {"CallSid": sid(), "From": f"client:{s.identity}", "s": s.ref, "SessionStatus": "ended",
                  "CallStatus": "completed"}
        good = sign(PUBLIC + path, params)
        other_path = sign(PUBLIC + "/twilio/other", params)
        wrong_token = sign(PUBLIC + path, params, "some-other-auth-token")
        tampered = dict(params, CallSid=sid())
        async with httpx.AsyncClient(base_url=env.base, timeout=5) as c:
            for label, sig, body in [("missing", None, params), ("empty", "", params), ("garbage", "AAAA", params),
                                     ("other path", other_path, params), ("wrong token", wrong_token, params),
                                     ("tampered body", good, tampered)]:
                r = await c.post(path, data=body, headers={"X-Twilio-Signature": sig} if sig is not None else {})
                assert r.status_code == 403, label
                assert r.text == "", label  # nothing is revealed
        assert env.store.get(s.ref).state == "issued"  # a rejected request changed nothing

    with running() as env:
        run(go(env))


def test_1_valid_signature_is_accepted():
    async def go(env: Env):
        s = env.new_session()
        r, _ = await env.call_voice(s)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/xml")

    with running() as env:
        run(go(env))


def test_1_relay_handshake_rejects_bad_or_missing_signatures():
    async def go(env: Env):
        for label, kw in [("missing", {"send_signature": False}), ("wrong token", {"auth_token": "other-token"}),
                          ("wrong url", {"signed_url": "wss://evil.test/relay"})]:
            relay = env.relay(**kw)
            with pytest.raises(websockets.exceptions.InvalidStatus) as e:
                await relay.connect()
            assert e.value.response.status_code == 403, label

    with running() as env:
        run(go(env))


def test_1_relay_accepts_either_documented_signed_url_form():
    async def go(env: Env):
        for url in ("wss://hfc.test/relay", "https://hfc.test/relay"):
            relay = env.relay(signed_url=url)
            await relay.connect()
            await relay.close()

    with running() as env:
        run(go(env))


def test_1_unconfigured_server_refuses_everything():
    async def go(env: Env):
        s = env.new_session()
        r, _ = await env.call_voice(s)
        assert r.status_code == 503
        with pytest.raises(websockets.exceptions.InvalidStatus):
            await env.relay().connect()
        assert env.store.get(s.ref).state == "issued"
        async with httpx.AsyncClient(base_url=env.base) as c:
            assert (await c.get("/healthz")).status_code == 200  # health still answers

    with running(auth_token=None) as env:
        run(go(env))


@pytest.mark.parametrize("make", [
    lambda: {"headers": {"content-type": "application/json"}, "content": b"{}"},
    lambda: {"headers": {"content-type": "application/x-www-form-urlencoded"}, "content": b"CallSid=a&CallSid=b"},
    lambda: {"data": {"x": "y" * 20000}},                            # oversized
])
def test_1_malformed_forms_are_rejected_before_anything_runs(make):
    async def go(env: Env):
        async with httpx.AsyncClient(base_url=env.base, timeout=5) as c:
            r = await c.post("/twilio/voice", **make())
        assert r.status_code == 400

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- 2. webhook session checks

def test_2_voice_connects_a_good_session_and_marks_it_used():
    async def go(env: Env):
        s = env.new_session()
        r, call_sid = await env.call_voice(s)
        root = ET.fromstring(r.text)
        relay = root.find("Connect/ConversationRelay")
        assert relay.attrib["url"] == "wss://hfc.test/relay"
        assert relay.attrib["profanityFilter"] == "false"
        assert [(p.attrib["name"], p.attrib["value"]) for p in relay.findall("Parameter")] == [("s", s.ref)]
        got = env.store.get(s.ref)
        assert (got.state, got.call_sid) == ("connecting", call_sid)

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("case", ["unknown", "reused", "expired", "ended", "wrong_identity", "bad_shape",
                                  "not_a_client", "bad_call_sid"])
def test_2_voice_refuses_with_goodbye(case):
    async def go(env: Env):
        s = env.new_session(ttl_s=0.15 if case == "expired" else 120)
        params = {"CallSid": sid(), "From": f"client:{s.identity}", "s": s.ref}
        if case == "unknown":
            params["s"] = "0" * 32
        elif case == "reused":
            first, _ = await env.call_voice(s)
            assert first.status_code == 200
        elif case == "expired":
            await asyncio.sleep(0.3)
        elif case == "ended":
            env.store.end(s.ref, "refused")
        elif case == "wrong_identity":
            params["From"] = "client:c" + "0" * 22
        elif case == "bad_shape":
            params["s"] = "nope"
        elif case == "not_a_client":
            params["From"] = "+15555550100"
        elif case == "bad_call_sid":
            params["CallSid"] = "CA123"
        r = await env.twilio.post("/twilio/voice", params)
        assert r.status_code == 200
        assert is_goodbye_twiml(r.text), r.text
        assert "ConversationRelay" not in r.text
        after = env.store.get(s.ref)
        expect = {"reused": "connecting", "ended": "ended"}.get(case, "issued")
        assert after.state == expect  # a refused call never moves a session it does not own

    with running() as env:
        run(go(env))


def test_2_store_failure_fails_closed():
    class Broken:
        def __getattr__(self, name):
            def boom(*a, **k):
                raise S.SessionStoreError("OperationalError")
            return boom

    async def go(env: Env):
        s = env.new_session()
        env.state._store = Broken()
        r, _ = await env.call_voice(s)
        assert is_goodbye_twiml(r.text)
        relay = env.relay()
        await relay.connect()
        await relay.setup(call_sid=sid(), session_ref=s.ref, identity=s.identity)
        await expect_refused(relay)

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- 3. bad setup gets goodbye plus end

def test_3_good_setup_activates_and_says_nothing():
    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        assert await relay.drain(quiet=0.3) == []
        assert env.store.get(s.ref).state == "active"
        assert env.state.registry.get(s.ref).call_sid == call_sid
        await relay.close()

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("case", ["wrong_call_sid", "unknown_ref", "wrong_identity", "never_voiced", "first_not_setup",
                                  "not_json", "bad_connection_type", "missing_params", "ended_session"])
def test_3_bad_setup_gets_goodbye_then_end(case):
    async def go(env: Env):
        s = env.new_session()
        r, call_sid = (None, sid()) if case == "never_voiced" else await env.call_voice(s)
        relay = env.relay()
        await relay.connect()
        if case == "wrong_call_sid":
            await relay.setup(call_sid=sid(), session_ref=s.ref, identity=s.identity)
        elif case == "unknown_ref":
            await relay.setup(call_sid=call_sid, session_ref="1" * 32, identity=s.identity)
        elif case == "wrong_identity":
            await relay.setup(call_sid=call_sid, session_ref=s.ref, identity="c" + "1" * 22)
        elif case == "never_voiced":
            await relay.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity)
        elif case == "first_not_setup":
            await relay.prompt("hello santa")
        elif case == "not_json":
            await relay._ws.send("this is not json")
        elif case == "bad_connection_type":
            await relay.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity, connection_type="takeover")
        elif case == "missing_params":
            await relay._send({"type": "setup", "callSid": call_sid, "from": f"client:{s.identity}"})
        elif case == "ended_session":
            env.store.end(s.ref, "refused")
            await relay.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity)
        await expect_refused(relay)
        assert env.state.registry.count() == 0  # no live call was created
        # A refused setup never activates a session.
        assert env.store.get(s.ref).state in {"issued", "connecting", "ended"}

    with running() as env:
        run(go(env))


def test_3_a_refused_setup_does_not_end_the_real_session():
    async def go(env: Env):
        s = env.new_session()
        _, call_sid = await env.call_voice(s)
        bad = env.relay()
        await bad.connect()
        await bad.setup(call_sid=sid(), session_ref=s.ref, identity=s.identity)  # wrong call
        await expect_refused(bad)
        assert env.store.get(s.ref).state == "connecting"
        good = env.relay()
        await good.connect()
        await good.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity)
        await wait_for(lambda: env.store.get(s.ref).state == "active")

    with running() as env:
        run(go(env))


def test_3_no_setup_in_time_closes_the_socket():
    async def go(env: Env):
        relay = env.relay()
        await relay.connect()
        await wait_for(lambda: relay.closed_by_server, timeout=4)

    with running(setup_timeout_s=0.3) as env:
        run(go(env))


def test_3_junk_flood_closes_the_socket():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        for _ in range(60):
            await relay._ws.send("not json")
        await wait_for(lambda: relay.closed_by_server)

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- 4. reconnect

def test_4_reconnect_resumes_the_same_call():
    async def go(env: Env):
        s = env.new_session()
        first, call_sid = await env.active(s)
        await first.close()
        again = env.relay()
        await again.connect()
        await again.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity, connection_type="reconnect")
        assert await again.drain(quiet=0.4) == []  # accepted: no goodbye
        assert env.store.get(s.ref).state == "active"
        await again.prompt("still here")  # reaches the Turn controller, which discards it: the button is off
        await wait_for(lambda: env.turn(s.ref).stats.discarded == 1)

    with running() as env:
        run(go(env))


def test_4_reconnect_replaces_a_stale_socket():
    async def go(env: Env):
        s = env.new_session()
        old, call_sid = await env.active(s)
        new = env.relay()
        await new.connect()
        await new.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity, connection_type="reconnect")
        await wait_for(lambda: old.closed_by_server)
        await new.prompt("hi")
        await wait_for(lambda: env.turn(s.ref).stats.discarded == 1)

    with running() as env:
        run(go(env))


def test_4_reconnect_with_another_call_sid_is_refused_and_harms_nothing():
    async def go(env: Env):
        s = env.new_session()
        first, call_sid = await env.active(s)
        await first.close()
        intruder = env.relay()
        await intruder.connect()
        await intruder.setup(call_sid=sid(), session_ref=s.ref, identity=s.identity, connection_type="reconnect")
        await expect_refused(intruder)
        assert env.store.get(s.ref).state == "active"
        legit = env.relay()
        await legit.connect()
        await legit.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity, connection_type="reconnect")
        assert await legit.drain(quiet=0.3) == []

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("case", ["process_lost_the_session", "session_ended", "never_active", "wrong_identity"])
def test_4_reconnect_to_a_lost_session_gets_goodbye(case):
    async def go(env: Env):
        s = env.new_session()
        if case == "never_active":
            _, call_sid = await env.call_voice(s)
        else:
            first, call_sid = await env.active(s)
            await first.close()
        if case == "process_lost_the_session":
            env.state.registry._live.clear()  # what a restart does
        elif case == "session_ended":
            env.state.end_session(s.ref, "hangup")
        relay = env.relay()
        await relay.connect()
        ident = "c" + "2" * 22 if case == "wrong_identity" else s.identity
        await relay.setup(call_sid=call_sid, session_ref=s.ref, identity=ident, connection_type="reconnect")
        await expect_refused(relay)

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- 5. one call per session

def test_5_a_second_call_on_the_same_session_is_refused():
    async def go(env: Env):
        s = env.new_session()
        first, call_sid = await env.active(s)
        second_resp, second_sid = await env.call_voice(s)
        assert is_goodbye_twiml(second_resp.text)
        late = env.relay()
        await late.connect()
        await late.setup(call_sid=second_sid, session_ref=s.ref, identity=s.identity)
        await expect_refused(late)
        got = env.store.get(s.ref)
        assert (got.state, got.call_sid) == ("active", call_sid)  # the first call is untouched
        assert await first.drain(quiet=0.3) == []

    with running() as env:
        run(go(env))


def test_5_an_ended_session_never_reopens_through_the_endpoints():
    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        env.state.end_session(s.ref, "hangup")
        r, _ = await env.call_voice(s)
        assert is_goodbye_twiml(r.text)
        late = env.relay()
        await late.connect()
        await late.setup(call_sid=call_sid, session_ref=s.ref, identity=s.identity, connection_type="reconnect")
        await expect_refused(late)
        assert env.store.get(s.ref).state == "ended"

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- connect-action and status

def test_connect_action_failed_plays_goodbye_and_ends_the_session():
    async def go(env: Env):
        s = env.new_session()
        _, call_sid = await env.active(s)
        r = await env.twilio.connect_action(call_sid=call_sid, session_status="failed", error_code="64101")
        assert r.status_code == 200 and is_goodbye_twiml(r.text)
        got = env.store.get(s.ref)
        assert (got.state, got.end_cause) == ("ended", "error")
        assert env.state.registry.get(s.ref) is None

    with running() as env:
        run(go(env))


def test_connect_action_ended_just_hangs_up():
    async def go(env: Env):
        s = env.new_session()
        _, call_sid = await env.active(s)
        r = await env.twilio.connect_action(call_sid=call_sid, session_status="ended")
        assert tags(r.text) == ["Response", "Hangup"]
        assert env.store.get(s.ref).state == "ended"

    with running() as env:
        run(go(env))


def test_connect_action_keeps_the_first_end_cause():
    async def go(env: Env):
        s = env.new_session()
        _, call_sid = await env.active(s)
        env.state.end_session(s.ref, "hangup")
        await env.twilio.connect_action(call_sid=call_sid, session_status="failed")
        assert env.store.get(s.ref).end_cause == "hangup"

    with running() as env:
        run(go(env))


def test_connect_action_for_an_unknown_call_gets_goodbye():
    async def go(env: Env):
        r = await env.twilio.connect_action(call_sid=sid(), session_status="failed")
        assert is_goodbye_twiml(r.text)

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("status,ends", [("completed", True), ("failed", True), ("no-answer", True),
                                         ("ringing", False), ("in-progress", False)])
def test_status_callback_ends_the_session_only_when_the_call_is_over(status, ends):
    async def go(env: Env):
        s = env.new_session()
        _, call_sid = await env.active(s)
        r = await env.twilio.post("/twilio/status", {"CallSid": call_sid, "CallStatus": status})
        assert r.status_code == 204
        got = env.store.get(s.ref)
        assert (got.state == "ended") is ends
        if ends:
            assert got.end_cause == "dropped"

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- ignoring prompts once ending

def test_prompts_reach_the_turn_controller_while_the_session_is_live():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        await relay.prompt("hello santa")
        await relay.prompt("a partial", last=False)
        await wait_for(lambda: env.turn(s.ref).stats.discarded == 1 and env.turn(s.ref).stats.partial_dropped == 1)

    with running() as env:
        run(go(env))


def test_prompts_after_the_session_starts_ending_are_ignored_over_the_socket():
    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        turn = env.turn(s.ref)
        await relay.prompt("before")
        await wait_for(lambda: turn.stats.discarded == 1)
        live = env.state.registry.get(s.ref)
        env.state.end_session(s.ref, "hangup")  # ending begins
        await relay.prompt("after the goodbye")
        await relay.prompt("and another")
        await wait_for(lambda: live.ignored_prompts == 2)
        assert turn.stats.discarded == 1 and turn.stats.accepted == 0  # the controller never saw them

    with running() as env:
        run(go(env))


def test_prompts_are_ignored_when_the_record_says_ended_even_if_the_flag_was_missed():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        live = env.state.registry.get(s.ref)
        env.store.end(s.ref, "dropped")  # ended by another path; the in-memory flag is not set
        assert live.ending is False
        await relay.prompt("late")
        await wait_for(lambda: live.ignored_prompts == 1)
        assert live.turn.stats.discarded == 0 and live.turn.stats.accepted == 0
        assert live.ending is True  # and now it is flagged
        assert live.turn.phase == "ended"

    with running() as env:
        run(go(env))


def test_dispatch_ignores_a_prompt_when_ending_and_never_reaches_the_controller():
    async def go():
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            deps = SimpleNamespace(auth_token=TEST_AUTH_TOKEN, public_base=PUBLIC, data_dir=Path(tmp), clip_base=CLIP, extra={})
            st = create_app(deps).state.hfc
            s = st.store().issue("judge_twilio", ttl_s=60)
            st.store().mark_connecting(s.ref, s.identity, sid())
            call = st.store().get(s.ref).call_sid
            st.store().mark_active(s.ref, call)
            live = st.start_live(s.ref, call, s.identity, None)
            await _dispatch(st, live, {"type": "prompt", "voicePrompt": "hi", "last": True})
            assert live.turn.stats.discarded == 1  # reached the controller (button is off)
            live.ending = True
            for _ in range(3):
                await _dispatch(st, live, {"type": "prompt", "voicePrompt": "hi", "last": True})
            assert live.turn.stats.discarded == 1 and live.ignored_prompts == 3
            assert live.accepts_prompts is False

    run(go())


def test_ending_error_code_ends_the_session_and_closes():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        await relay.error(64105, "session ended")
        await wait_for(lambda: env.store.get(s.ref).state == "ended")
        assert env.store.get(s.ref).end_cause == "error"
        await wait_for(lambda: relay.closed_by_server)

    with running() as env:
        run(go(env))


def test_tts_error_codes_do_not_end_the_session():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        await relay.error(64111, "tts error")
        await asyncio.sleep(0.3)
        assert env.store.get(s.ref).state == "active"

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- logs and outbound policy

def test_logs_are_content_free_across_a_whole_call():
    class Cap(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.lines: list[str] = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    cap = Cap()
    root = logging.getLogger()
    root.addHandler(cap)
    old = root.level
    root.setLevel(logging.DEBUG)
    secrets_seen: list[str] = []

    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        secrets_seen.extend([s.ref, s.identity, call_sid, "super secret child words", TEST_AUTH_TOKEN])
        await relay.prompt("super secret child words")
        await env.twilio.post("/twilio/voice", {"CallSid": sid(), "From": f"client:{s.identity}", "s": s.ref},
                              signature=False)
        await env.twilio.connect_action(call_sid=call_sid, session_status="ended")
        await relay.prompt("super secret child words")
        await asyncio.sleep(0.3)

    try:
        with running() as env:
            run(go(env))
    finally:
        root.removeHandler(cap)
        root.setLevel(old)
    text = "\n".join(cap.lines)
    assert text  # something was logged
    for secret in secrets_seen:
        assert secret not in text


def test_the_server_never_sends_anything_but_text_play_end():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        bad = env.relay()
        await bad.connect()
        await bad.prompt("not a setup")
        await expect_refused(bad)
        relay.assert_no_violations()

    with running() as env:
        run(go(env))


def test_settings_ready_requires_token_and_https_origin():
    from server.settings import Settings
    base = dict(goodbye_url=None, greeting=None, voice=None, data_dir=Path("x"))
    assert Settings(auth_token="t", public_base="https://a.example", **base).ready
    assert not Settings(auth_token=None, public_base="https://a.example", **base).ready
    assert not Settings(auth_token="t", public_base=None, **base).ready
    assert not Settings(auth_token="t", public_base="http://a.example", **base).ready
    assert not Settings(auth_token="t", public_base="https://a.example/path", **base).ready
    assert not Settings(auth_token="t", public_base="https://u:p@a.example", **base).ready
    env = {"TWILIO_AUTH_TOKEN": "t", "HFC_PUBLIC_URL": "https://a.example"}
    assert Settings.from_env(env).ready and not Settings.from_env({}).ready
