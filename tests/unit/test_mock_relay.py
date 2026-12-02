"""Task 1.5: the mock ConversationRelay itself (not our server).

A tiny stand-in server sends a scripted mix of good and bad messages, so these tests prove the
mock records outbound messages, detects violations, and signs handshakes and POSTs the way
Twilio's RequestValidator expects.
"""
import asyncio
import json

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route, WebSocketRoute
from twilio.request_validator import RequestValidator

from tests.harness import serve
from tests.mock_relay import TEST_AUTH_TOKEN, MockRelay, TwilioHttp, validate_outbound

SEEN: dict = {}


async def relay(ws):
    SEEN["signature"] = ws.headers.get("x-twilio-signature")
    await ws.accept()
    setup = json.loads(await ws.receive_text())
    SEEN["setup"] = setup
    prompt = json.loads(await ws.receive_text())
    SEEN["prompt"] = prompt
    await ws.send_text(json.dumps({"type": "text", "token": "Ho ho!", "last": True, "interruptible": True,
                                   "preemptible": True}))
    await ws.send_text(json.dumps({"type": "play", "source": "https://example.com/clip.mp3", "interruptible": True}))
    await ws.send_text(json.dumps({"type": "config", "session": {"interruptible": "none"}}))  # policy violation
    await ws.send_text(json.dumps({"type": "text", "token": "x", "colour": "red"}))           # unknown field
    await ws.send_text(json.dumps({"type": "end", "handoffData": "{\"cause\":\"goodbye\"}"}))
    await ws.close()


async def voice(request: Request):
    form = dict(await request.form())
    ok = RequestValidator(TEST_AUTH_TOKEN).validate("https://public.example" + request.url.path, form,
                                                    request.headers.get("x-twilio-signature", ""))
    return PlainTextResponse("valid" if ok else "invalid")


APP = Starlette(routes=[WebSocketRoute("/relay", relay), Route("/twilio/voice", voice, methods=["POST"])])


def test_validate_outbound_rules():
    assert validate_outbound({"type": "text", "token": "hi", "last": True}) == []
    assert validate_outbound({"type": "play", "source": "https://a.b/c.mp3", "loop": 1}) == []
    assert validate_outbound({"type": "end"}) == []
    assert validate_outbound({"type": "sendDigits", "digits": "1"})        # policy: not allowed
    assert validate_outbound({"type": "play", "source": "http://a.b/c.mp3"})  # not https
    assert validate_outbound({"type": "text", "token": None})
    assert validate_outbound({"type": "text", "token": "a", "last": "yes"})
    assert validate_outbound(["not", "an", "object"])


def test_mock_relay_records_and_flags_violations():
    async def run(base):
        ws_url = base.replace("http://", "ws://") + "/relay"
        m = MockRelay(ws_url=ws_url, signed_url="wss://public.example/relay")
        await m.connect()
        await m.setup(call_sid="CA" + "1" * 32, session_ref="ref123", identity="c_abc")
        await m.prompt("I want a red bike")
        await m.drain(quiet=0.5)
        await m.close()
        return m

    with serve(APP) as base:
        m = asyncio.run(run(base))
    assert [x["type"] for x in m.outbound] == ["text", "play", "config", "text", "end"]
    assert any("config" in v for v in m.violations)
    assert any("unknown fields" in v for v in m.violations)
    assert m.closed_by_server
    assert SEEN["setup"]["customParameters"] == {"s": "ref123"}
    assert SEEN["prompt"]["last"] is True
    assert RequestValidator(TEST_AUTH_TOKEN).validate("wss://public.example/relay", {}, SEEN["signature"])


def test_twilio_http_signature_validates():
    async def run(base):
        sim = TwilioHttp(base_url=base, public_base="https://public.example")
        good = await sim.voice(identity="c_abc", session_ref="ref123", call_sid="CA" + "2" * 32)
        bad = await sim.post("/twilio/voice", {"From": "client:x"}, signature=False)
        return good.text, bad.text

    with serve(APP) as base:
        good, bad = asyncio.run(run(base))
    assert good == "valid"
    assert bad == "invalid"
