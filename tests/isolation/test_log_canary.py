"""Task 2.13: the log canary (R12.5, R13.3). MOCK.

A whole mocked session runs with canary strings in every place child or provider text can appear: the child's words,
a first name, an identifier, the model's reply, a model error message, a screen error message, and a Twilio error
description. Every captured output (all loggers at DEBUG, stdout, stderr, and every file the server wrote in its data
directory) must contain none of them. Santa's own screened reply is allowed only in the relay `text` message.
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml

import server.pipeline as P
from server.app import create_app
from server.config import ROOT
from server.providers.mock_model import MockModel
from server.providers.mock_screen import MockScreen

CLIPS = "https://assets.hfc.test/clips/santa/v1"
CHILD_WORD = "zorbleplonk"
NAME = "Quillamina"
PHONE = "415 555 0199"
REPLY_WORD = "Glimmerwick"
MODEL_ERR = "canary-model-error-text"
SCREEN_ERR = "canary-screen-error-text"
TWILIO_ERR = "canary-twilio-description"
NEVER = [CHILD_WORD, NAME, PHONE, MODEL_ERR, SCREEN_ERR, TWILIO_ERR]


class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_text(self, s: str) -> None:
        self.sent.append(json.loads(s))


def test_a_full_mock_session_leaks_no_canary(capsys, caplog):
    caplog.set_level(logging.DEBUG)
    sad = yaml.safe_load((ROOT / "rules" / "lane2_signals.yaml").read_text(encoding="utf-8"))["sadness_or_worry"][0]
    with tempfile.TemporaryDirectory(prefix="hfc-canary-", ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        model = MockModel(script=[{"reply": f"Ho ho! {REPLY_WORD} sounds like a cozy name for a sled.", "lane2": "none"}])
        screen = MockScreen(script=[{"pass": True}])
        deps = SimpleNamespace(auth_token="t", public_base="https://hfc.test", data_dir=tmp, clip_base=CLIPS,
                               author_test_secret="eval-author-secret-not-real", model=model, screen=screen, extra={})
        st = create_app(deps).state.hfc
        pipe = P.Pipeline(st)
        ws = FakeWs()

        async def session():
            s = st.store().issue("author_test", ttl_s=60)
            st.set_session_options(s.ref, first_names=(NAME,), real_mode="keep_magic")
            sid = "CA" + "c" * 32
            st.store().mark_connecting(s.ref, s.identity, sid)
            st.store().mark_active(s.ref, sid)
            live = st.start_live(s.ref, sid, s.identity, ws)
            # 1. Child words, a first name, an identifier, and a Lane 2 phrase (a note is written). Santa replies.
            await pipe.on_turn(live, f"{NAME} here, call me at {PHONE}. {sad}. My sled is called {CHILD_WORD}.")
            # 2. The model raises with canary text in its message: a recovery clip.
            model.script = [{"error": MODEL_ERR}]
            await pipe.on_turn(live, f"tell me about {CHILD_WORD} again")
            # 3. The screen raises with canary text: a safe clip.
            model.script = [{"reply": "Ho ho! The elves are busy wrapping.", "lane2": "none"}]
            screen.script = [{"error": SCREEN_ERR}]
            await pipe.on_turn(live, f"what do elves do with {CHILD_WORD}")
            # 4. A Twilio TTS error whose description carries canary text; then the hang-up goodbye.
            await pipe.on_error(live, {"type": "error", "description": f"{TWILIO_ERR} (code: 64111)"})
            await st.hangup(live)

        asyncio.run(session())
        files = {p.name: p.read_bytes().decode("utf-8", "replace") for p in tmp.rglob("*") if p.is_file()}

    out = capsys.readouterr()
    captured = {"logs": caplog.text, "stdout": out.out, "stderr": out.err, **files}
    non_text = json.dumps([m for m in ws.sent if m["type"] != "text"])
    for where, text in {**captured, "relay non-text messages": non_text}.items():
        for c in NEVER + [REPLY_WORD]:
            assert c.lower() not in text.lower(), f"canary #{(NEVER + [REPLY_WORD]).index(c)} found in {where}"
    spoken = " ".join(m.get("token", "") for m in ws.sent if m["type"] == "text")
    for c in NEVER:
        assert c.lower() not in spoken.lower(), f"canary #{NEVER.index(c)} reached the child"
    # Positive checks, so the test cannot pass vacuously.
    assert REPLY_WORD in spoken, "the first Turn did not produce a spoken reply"
    assert caplog.records, "no log records were captured"
    assert "notes.db" in files, "no note was written"
    assert NAME not in model.all_input_text() and PHONE not in model.all_input_text()
    kinds = [m["type"] for m in ws.sent]
    assert kinds[-1] == "end" and "play" in kinds
