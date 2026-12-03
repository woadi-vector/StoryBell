"""Mock-mode driver: runs one eval case against our server over real local sockets (task 1.7).

This is also the contract Phase 2 must meet. The server must provide:
  server.app.create_app(test_deps=TestDeps(...))   injects the mocks and test settings
  POST /api/test/session  (Bearer author test secret; JSON {first_names, real_mode})
                          -> {"ref", "identity", "ui_token"}
  POST /twilio/voice      signed form POST -> TwiML containing <ConversationRelay ...>
  WS   /ui?token=...      state messages down; {"t":"btn"} and {"t":"hangup"} up
  WS   /relay             signed handshake; ConversationRelay messages
  content-free JSON log events on the "hfc" logger, including
    {"event":"turn_gates","lane1":...} once per Turn and {"event":"note_written","label":...}

Until Phase 2 exists, create_app() takes no test_deps, so every case fails with a harness error.
That is expected (task 1.8).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import websockets

from evals.observation import Observation
from server.providers.mock_model import MockModel
from server.providers.mock_screen import MockScreen
from tests.harness import serve
from tests.mock_relay import TEST_AUTH_TOKEN, MockRelay, TwilioHttp

PUBLIC_BASE = "https://hfc.test"
AUTHOR_TEST_SECRET = "eval-author-secret-not-real"


@dataclass
class TestDeps:
    """What the eval harness injects into the server (Phase 2 accepts this)."""
    model: MockModel
    screen: MockScreen
    data_dir: Path
    auth_token: str = TEST_AUTH_TOKEN
    public_base: str = PUBLIC_BASE
    author_test_secret: str = AUTHOR_TEST_SECRET
    clip_base: str = "https://assets.hfc.test/clips/santa/v1"
    extra: dict[str, Any] = field(default_factory=dict)

    __test__ = False  # not a pytest test class


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []
        self.records: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:  # never let capture break a run
            line = "<unformattable record>"
        self.lines.append(line)
        if record.name == "hfc":
            try:
                self.records.append(json.loads(record.getMessage()))
            except ValueError:
                pass


async def _ui_reader(ws, states: list[str]) -> None:
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if msg.get("t") == "state":
                states.append(msg.get("v"))
    except websockets.ConnectionClosed:
        pass


def _no_handler(capture: "_Capture | None", since: int) -> bool:
    """True once the server logs that a finished Turn had no pipeline to go to (the build is incomplete)."""
    if capture is None:
        return False
    return any(r.get("event") == "turn" and r.get("outcome") == "no_handler" for r in capture.records[since:])


async def _wait(pred, timeout: float) -> bool:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    return False


async def _drive(base: str, case: dict[str, Any], deps: TestDeps, obs: Observation,
                 capture: "_Capture | None" = None) -> None:
    cfg = case.get("config") or {}
    async with httpx.AsyncClient(base_url=base, timeout=5.0) as http:
        r = await http.post("/api/test/session", json={"first_names": cfg.get("first_names", []),
                                                       "real_mode": cfg.get("real_mode", "keep_magic")},
                            headers={"Authorization": f"Bearer {deps.author_test_secret}"})
        if r.status_code != 200:
            obs.harness_errors.append(f"server not ready: /api/test/session returned {r.status_code}")
            return
        sess = r.json()
    call_sid = "CA" + os.urandom(16).hex()
    twilio = TwilioHttp(base_url=base, public_base=deps.public_base, auth_token=deps.auth_token)
    v = await twilio.voice(identity=sess["identity"], session_ref=sess["ref"], call_sid=call_sid)
    if v.status_code != 200 or "<ConversationRelay" not in v.text:
        obs.harness_errors.append(f"server not ready: /twilio/voice returned {v.status_code}")
        return
    ws_base = base.replace("http://", "ws://")
    ui = await websockets.connect(f"{ws_base}/ui")   # no token in the URL (author decision 2026-12-02)
    await ui.send(json.dumps({"t": "auth", "v": sess["ui_token"]}))
    ui_task = asyncio.create_task(_ui_reader(ui, obs.ui_states))
    relay = MockRelay(ws_url=f"{ws_base}/relay", signed_url=deps.public_base.replace("https://", "wss://") + "/relay",
                      auth_token=deps.auth_token)
    await relay.connect()
    await relay.setup(call_sid=call_sid, session_ref=sess["ref"], identity=sess["identity"])
    # Start only once the call is live: the page gets "idle" when it authenticates and again when the call starts.
    # A real page cannot press the button before the call connects.
    if not await _wait(lambda: len(obs.ui_states) >= 2, 3.0):
        obs.harness_errors.append("server not ready: call never became live")
    counts: dict[str, int] = {}

    def mark(label: str) -> None:
        counts[label] = counts.get(label, 0) + 1
        name = label if counts[label] == 1 else f"{label}#{counts[label]}"
        obs.marks.append((len(relay.outbound), name))

    for step in case["steps"]:
        kind, arg = next(iter(step.items()))
        if obs.harness_errors:
            break
        if kind == "btn":
            mark(f"btn_{arg}")
            seen = len(obs.ui_states)
            await ui.send(json.dumps({"t": "btn", "v": arg}))
            if arg == "on":
                # The child speaks after the button responds. Twilio's final transcripts also arrive well after.
                await _wait(lambda: "listening" in obs.ui_states[seen:], 2.0)
        elif kind == "say":
            await relay.prompt(str(arg))
        elif kind == "interrupt":
            mark("interrupt")
            await relay.interrupt(str(arg or ""))
        elif kind == "speaker":
            await relay.speaker(arg[0], arg[1])
        elif kind == "tts_error":
            await relay.error(int(arg), "TTS provider error")
        elif kind == "hangup":
            mark("hangup")
            await ui.send(json.dumps({"t": "hangup"}))
        elif kind == "wait":
            await asyncio.sleep(float(arg))
        elif kind == "await_reply":
            # Wait for Santa's reply, up to 8 s. Fail fast if the server reports it has no pipeline for the Turn.
            since = len(capture.records) if capture else 0
            deadline = asyncio.get_running_loop().time() + 8.0
            while asyncio.get_running_loop().time() < deadline:
                m = await relay.next_message(timeout=0.2)
                if m and (m.get("type") == "play" or (m.get("type") == "text" and m.get("last"))):
                    break
                if _no_handler(capture, since):
                    obs.harness_errors.append("server not ready: no Turn pipeline")
                    break
            if obs.harness_errors:
                break
        elif kind == "mark":
            mark(str(arg))
    await asyncio.sleep(0.2)
    await relay.drain(quiet=0.5)
    await relay.close()
    await ui.close()
    await asyncio.wait([ui_task], timeout=2)
    obs.outbound = list(relay.outbound)
    obs.relay_violations = list(relay.violations)


def run_case(case: dict[str, Any]) -> Observation:
    """Run one case in MOCK mode and return what was observed."""
    obs = Observation()
    model = MockModel(script=case.get("model_script") or [{"reply": "Ho ho ho! Tell me more.", "lane2": "none"}])
    screen = MockScreen(script=case.get("screen_script") or [{"pass": True}])
    capture = _Capture()
    capture.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(capture)
    old_level = root.level
    root.setLevel(logging.DEBUG)
    os.environ["HFC_LOG_STRICT"] = "1"
    os.environ["HFC_ENABLE_TEST_MINTING"] = "true"   # the eval harness uses the test-mode route (task 2.12a)
    try:
        with tempfile.TemporaryDirectory(prefix="hfc-eval-") as tmp:
            deps = TestDeps(model=model, screen=screen, data_dir=Path(tmp))
            private = Path(os.environ.get("HFC_GUARDIAN_PRIVATE_DIR") or Path(__file__).resolve().parent.parent / "guardian-private")
            if private.is_dir():
                deps.extra["guardian_private_dir"] = str(private)  # the hash-pinned floor, if present
            try:
                from server.app import create_app
                app = create_app(test_deps=deps)
            except TypeError:
                obs.harness_errors.append("server not ready: create_app() does not accept test_deps (Phase 2)")
                return obs
            with serve(app) as base:
                try:
                    asyncio.run(_drive(base, case, deps, obs, capture))
                except (OSError, websockets.WebSocketException, httpx.HTTPError, KeyError) as e:
                    obs.harness_errors.append(f"server not ready: {type(e).__name__}")
    finally:
        root.removeHandler(capture)
        root.setLevel(old_level)
        os.environ.pop("HFC_LOG_STRICT", None)
        os.environ.pop("HFC_ENABLE_TEST_MINTING", None)
        obs.model_inputs = model.all_input_text()
        obs.model_calls = len(model.calls)
        obs.log_records = capture.records
        obs.log_text = "\n".join(capture.lines)
    return obs
