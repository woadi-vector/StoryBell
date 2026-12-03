"""Task 2.4: the UI channel and Turn assembly over real local sockets (design isolation tests 8 and 9).

Local only: a real uvicorn on 127.0.0.1, the mock ConversationRelay, fake secrets, a temp data dir. MOCK.
"""
from __future__ import annotations

import asyncio
import json

import pytest
import websockets

from server import ui_channel as U
from tests.isolation.test_twilio_endpoints import Env, run, running, sid, wait_for  # noqa: F401 (shared helpers)

SECRET = "test-ui-secret-not-real-0123456789"  # the default in Settings.from_test_deps


@pytest.fixture(autouse=True)
def strict_logs(monkeypatch):
    monkeypatch.setenv("HFC_LOG_STRICT", "1")


class Ui:
    """The child's page, as far as the server can tell."""

    def __init__(self, ws):
        self.ws = ws
        self.states: list[str] = []
        self.frames: list[str] = []
        self.close_code: int | None = None
        self.closed = False
        self._task = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                self.frames.append(raw)
                msg = json.loads(raw)
                if msg.get("t") == "state":
                    self.states.append(msg["v"])
        except websockets.ConnectionClosed as e:
            self.close_code = e.rcvd.code if e.rcvd else None
        finally:
            self.closed = True

    async def send(self, obj):
        await self.ws.send(obj if isinstance(obj, (str, bytes)) else json.dumps(obj))

    async def btn(self, v):
        await self.send({"t": "btn", "v": v})

    async def close(self):
        await self.ws.close()
        await asyncio.wait([self._task], timeout=2)


def token(ref: str, ttl: int = 120) -> str:
    return U.mint_ui_token(SECRET, ref, ttl)


async def open_ui(env: Env, ref: str, tok: str | None = None) -> Ui:
    """Open /ui with no query string, then send the token as the first message (author decision 2026-12-02)."""
    ws = await websockets.connect(f"{env.ws_base}/ui")
    await ws.send(json.dumps({"t": "auth", "v": tok if tok is not None else token(ref)}))
    ui = Ui(ws)
    await wait_for(lambda: ui.states or ui.closed)  # the first state message means auth succeeded
    return ui


async def refused_after_auth(env: Env, first) -> int | None:
    """Connect, send `first` (or nothing), and return the close code. Asserts nothing else was sent."""
    ws = await websockets.connect(f"{env.ws_base}/ui")
    if first is not None:
        await ws.send(first if isinstance(first, (str, bytes)) else json.dumps(first))
    got = []
    try:
        async for raw in ws:
            got.append(raw)
    except websockets.ConnectionClosed:
        pass
    assert got == [], "the server must say nothing before a valid token"
    return ws.close_code


# ---------------------------------------------------------------- isolation test 8: the channel is strict

def test_8_bad_tokens_are_refused_after_the_first_message():
    async def go(env: Env):
        s = env.new_session()
        good = token(s.ref)
        ref, exp, mac = good.split(".")
        cases = {
            "empty": {"t": "auth", "v": ""},
            "garbage": {"t": "auth", "v": "not-a-token"},
            "wrong secret": {"t": "auth", "v": U.mint_ui_token("another-secret-not-real-0123456789", s.ref, 120)},
            "expired": {"t": "auth", "v": U.mint_ui_token(SECRET, s.ref, 1, now=1000)},
            "tampered ref": {"t": "auth", "v": f"{'cd' * 16}.{exp}.{mac}"},
            "tampered expiry": {"t": "auth", "v": f"{ref}.{int(exp) + 500}.{mac}"},
            "unknown session": {"t": "auth", "v": U.mint_ui_token(SECRET, "ee" * 16, 120)},
            "wrong type": {"t": "btn", "v": "on"},
            "extra key": {"t": "auth", "v": good, "x": 1},
            "not a string": {"t": "auth", "v": 5},
            "not json": "auth " + good,
            "binary": json.dumps({"t": "auth", "v": good}).encode(),
            "oversized": {"t": "auth", "v": good + "x" * 200},
        }
        for label, first in cases.items():
            assert await refused_after_auth(env, first) == 1008, label
        ui = await open_ui(env, s.ref)  # and the genuine one still works
        await wait_for(lambda: ui.states == ["idle"])
        await ui.close()

    with running() as env:
        run(go(env))


def test_8_no_token_within_the_timeout_closes_the_socket():
    async def go(env: Env):
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        assert await refused_after_auth(env, None) == 1008
        assert loop.time() - t0 < 1.5

    with running(ui_auth_timeout_s=0.3) as env:
        run(go(env))


def test_8_the_default_auth_timeout_is_two_seconds():
    from server.settings import Settings
    assert Settings.from_env({}).ui_auth_timeout_s == 2.0


def test_8_a_token_in_the_url_is_refused_before_the_socket_opens():
    async def go(env: Env):
        s = env.new_session()
        for url in (f"/ui?token={token(s.ref)}", "/ui?x=1", "/ui?"+token(s.ref)):
            with pytest.raises(websockets.exceptions.InvalidStatus) as e:
                await websockets.connect(env.ws_base + url)
            assert e.value.response.status_code == 403, url

    with running() as env:
        run(go(env))


def test_8_a_second_auth_message_is_a_violation():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        ui = await open_ui(env, s.ref)
        await wait_for(lambda: ui.states == ["idle"])
        await ui.send({"t": "auth", "v": token(s.ref)})
        await wait_for(lambda: ui.closed)
        assert ui.close_code == 1008

    with running() as env:
        run(go(env))


def test_8_a_token_for_an_ended_session_is_refused():
    async def go(env: Env):
        s = env.new_session()
        env.store.end(s.ref, "refused")
        assert await refused_after_auth(env, {"t": "auth", "v": token(s.ref)}) == 1008

    with running() as env:
        run(go(env))


def test_8_unconfigured_secret_refuses_everything():
    async def go(env: Env):
        with pytest.raises(websockets.exceptions.InvalidStatus):
            await websockets.connect(f"{env.ws_base}/ui")

    with running(ui_token_secret="") as env:
        run(go(env))


@pytest.mark.parametrize("label,payload", [
    ("unknown type", {"t": "say", "v": "hello santa"}),
    ("text field", {"t": "btn", "v": "on", "text": "i am five"}),
    ("text value", {"t": "btn", "v": "my name is Pat"}),
    ("transcript", {"t": "transcript", "v": "hello"}),
    ("state from the page", {"t": "state", "v": "speaking"}),
    ("over 64 bytes", {"t": "btn", "v": "on", "pad": "x" * 80}),
    ("not json", "this is not json"),
    ("json list", "[1,2]"),
    ("binary", b'{"t":"hangup"}'),
])
def test_8_the_channel_refuses_anything_outside_its_schema(label, payload):
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await wait_for(lambda: ui.states == ["idle"])
        await ui.send(payload)
        await wait_for(lambda: ui.closed)
        assert ui.close_code == 1008, label
        turn = env.turn(s.ref)
        assert turn.state == "idle" and turn.stats.accepted == 0  # it had no effect
        assert env.store.get(s.ref).state == "active"

    with running() as env:
        run(go(env))


def test_8_the_server_only_ever_sends_enum_state_messages():
    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("my name is Pat and I live at 12 Elm Street", True)
        await ui.btn("off")
        await wait_for(lambda: env.turns, timeout=3)
        await wait_for(lambda: ui.states[-1:] == ["idle"])
        await relay.prompt("more words")
        await ui.send({"t": "hangup"})
        await wait_for(lambda: ui.states[-1:] == ["ended"])
        assert ui.frames, "expected state frames"
        for raw in ui.frames:
            assert len(raw.encode()) <= 64
            msg = json.loads(raw)
            assert set(msg) == {"t", "v"} and msg["t"] == "state" and msg["v"] in U.UI_STATES
        blob = "".join(ui.frames)
        for secret in (s.ref, s.identity, call_sid, "Pat", "Elm", "name"):
            assert secret not in blob

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- turn assembly end to end

def test_a_full_turn_over_the_wire():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await wait_for(lambda: ui.states == ["idle"])
        await ui.btn("on")
        await wait_for(lambda: ui.states[-1:] == ["listening"])
        await relay.prompt("I want a")
        await relay.prompt("half a wor", last=False)    # partial: never kept
        await asyncio.sleep(0.1)                          # a pause with the button still on
        await relay.prompt("toy train")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 2)
        await ui.btn("off")
        await wait_for(lambda: env.turns == ["I want a toy train"])
        await wait_for(lambda: ui.states[-1:] == ["idle"])
        assert ui.states == ["idle", "listening", "thinking", "idle"]
        assert env.turn(s.ref).stats.partial_dropped == 1
        assert env.empties == []

    with running() as env:
        run(go(env))


def test_the_last_final_after_button_off_is_kept():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("hello santa")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 1)
        await ui.btn("off")
        await relay.prompt("it is me")                   # arrives inside final_after_off
        await wait_for(lambda: env.turns == ["hello santa it is me"])

    with running(final_after_off_s=0.4) as env:
        run(go(env))


def test_an_empty_turn_plays_ask_again_and_says_nothing_else():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await ui.btn("off")
        await wait_for(lambda: env.empties == [1])
        assert env.turns == []

    with running() as env:
        run(go(env))


def test_max_turn_ends_the_turn_without_a_button_off():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("a long story")
        await wait_for(lambda: env.turns == ["a long story"], timeout=4)
        assert ui.states[:3] == ["idle", "listening", "thinking"]
        assert env.turn(s.ref).stats.max_turn_hits == 1

    with running(max_turn_s=0.4) as env:
        run(go(env))


# ---------------------------------------------------------------- isolation test 9: no prompt outside listening is read

def test_9_a_prompt_outside_listening_never_reaches_the_pipeline():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        turn = env.turn(s.ref)
        await relay.prompt("said while idle")                          # idle
        await wait_for(lambda: turn.stats.discarded == 1)
        await ui.btn("on")
        await relay.prompt("said while listening")
        await wait_for(lambda: turn.stats.accepted == 1)
        await ui.btn("off")
        await wait_for(lambda: env.turns == ["said while listening"])
        await wait_for(lambda: ui.states[-1:] == ["idle"])
        await relay.prompt("said after the turn")                      # idle again
        await wait_for(lambda: turn.stats.discarded == 2)
        await ui.send({"t": "hangup"})
        await wait_for(lambda: ui.states[-1:] == ["ended"])
        await relay.prompt("said after hang-up")                       # ending
        await asyncio.sleep(0.3)
        assert env.turns == ["said while listening"]                   # only the listened words were handed on
        assert all("said while idle" not in t and "after" not in t for t in env.turns)

    with running() as env:
        run(go(env))


def test_9_prompts_while_the_pipeline_is_busy_are_discarded():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("first")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 1)
        await ui.btn("off")
        await wait_for(lambda: env.turns == ["first"])
        await relay.prompt("second, too late")
        await wait_for(lambda: env.turn(s.ref).stats.discarded >= 1)
        await asyncio.sleep(0.4)
        assert env.turns == ["first"]

    with running() as env:
        run(go(env))


# ---------------------------------------------------------------- hang-up, reconnect, ordering

def test_hangup_ends_the_session_and_tells_the_page():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("this will never be sent")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 1)
        await ui.send({"t": "hangup"})
        await wait_for(lambda: ui.states[-1:] == ["ended"])
        assert "ending" in ui.states
        got = env.store.get(s.ref)
        assert (got.state, got.end_cause) == ("ended", "hangup")
        await asyncio.sleep(0.3)
        assert env.turns == []  # the half-finished Turn was dropped, not sent

    with running(final_after_off_s=0.2) as env:
        run(go(env))


def test_buttons_before_the_call_is_connected_do_nothing():
    async def go(env: Env):
        s = env.new_session()
        ui = await open_ui(env, s.ref)  # the page connects before the relay does
        await wait_for(lambda: ui.states == ["idle"])
        await ui.btn("on")
        await ui.send({"t": "hangup"})
        await asyncio.sleep(0.2)
        assert not ui.closed and env.store.get(s.ref).state == "issued"
        relay, _ = await env.active(s)  # the call still goes through
        await ui.btn("on")
        await wait_for(lambda: ui.states[-1:] == ["listening"])

    with running() as env:
        run(go(env))


def test_a_page_that_connects_late_is_told_the_current_state():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        first = await open_ui(env, s.ref)
        await first.btn("on")
        await wait_for(lambda: first.states[-1:] == ["listening"])
        late = await open_ui(env, s.ref)
        await wait_for(lambda: late.states == ["listening"])
        await wait_for(lambda: first.closed)  # one page per session: the new one replaces the old

    with running() as env:
        run(go(env))


def test_the_page_dropping_does_not_end_the_call():
    async def go(env: Env):
        s = env.new_session()
        await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.close()
        await asyncio.sleep(0.2)
        assert env.store.get(s.ref).state == "active"
        assert env.state.registry.ui(s.ref) is None

    with running() as env:
        run(go(env))


def test_ending_the_session_elsewhere_tells_the_page_and_drops_the_buffer():
    async def go(env: Env):
        s = env.new_session()
        relay, _ = await env.active(s)
        ui = await open_ui(env, s.ref)
        await ui.btn("on")
        await relay.prompt("half a turn")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 1)
        env.state.end_session(s.ref, "dropped")      # e.g. the status callback
        await wait_for(lambda: ui.states[-1:] == ["ended"])
        await asyncio.sleep(0.3)
        assert env.turns == []

    with running() as env:
        run(go(env))


def test_the_ui_channel_logs_nothing_with_content():
    import logging

    class Cap(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    from server.logging import ThirdPartyFilter

    cap = Cap()
    cap.addFilter(ThirdPartyFilter())  # the filter production installs: third-party records are reduced to a stub
    root = logging.getLogger()
    root.addHandler(cap)
    old = root.level
    root.setLevel(logging.DEBUG)
    seen: list[str] = []

    async def go(env: Env):
        s = env.new_session()
        relay, call_sid = await env.active(s)
        tok = token(s.ref)
        seen.extend([s.ref, s.identity, call_sid, tok, "purple elephant words"])
        ui = await open_ui(env, s.ref, tok)
        await ui.btn("on")
        await relay.prompt("purple elephant words")
        await wait_for(lambda: env.turn(s.ref).stats.accepted == 1)
        await ui.btn("off")
        await wait_for(lambda: env.turns)
        await ui.send({"t": "say", "v": "purple elephant words"})  # a violation is logged without its content
        await wait_for(lambda: ui.closed)

    try:
        with running() as env:
            run(go(env))
    finally:
        root.removeHandler(cap)
        root.setLevel(old)
    text = "\n".join(cap.lines)
    assert text
    for secret in seen:
        assert secret not in text
