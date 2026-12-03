"""Task 2.12a: POST /api/test/session, the author test path, test mode only (R1.8). Fake secrets and temp dirs;
no Twilio call. MOCK."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx
import jwt
import pytest
from starlette.testclient import TestClient

from server.app import create_app
from server.tokens import IDENTITY_RE
from server.ui_channel import verify_ui_token
from tests.isolation.test_twilio_endpoints import Env, run, running

ROOT = Path(__file__).resolve().parents[2]
SECRET = "eval-author-secret-not-real"     # the TestDeps default used by running()
UI_SECRET = "test-ui-secret-not-real-0123456789"
FAKE_TWILIO = {"TWILIO_ACCOUNT_SID": "AC" + "0" * 32, "TWILIO_API_KEY_SID": "SK" + "1" * 32,
               "TWILIO_API_KEY_SECRET": "fake-secret-for-tests-only-0123456789", "TWILIO_TWIML_APP_SID": "AP" + "2" * 32}


@pytest.fixture(autouse=True)
def strict_logs(monkeypatch):
    monkeypatch.setenv("HFC_LOG_STRICT", "1")


@pytest.fixture
def test_mode(monkeypatch):
    monkeypatch.setenv("HFC_ENABLE_TEST_MINTING", "true")


async def post(env: Env, body=None, *, token: str | None = SECRET, raw: bytes | None = None) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    async with httpx.AsyncClient(base_url=env.base, timeout=5) as c:
        if raw is not None:
            return await c.post("/api/test/session", content=raw, headers={**headers, "content-type": "application/json"})
        return await c.post("/api/test/session", json=body if body is not None else {}, headers=headers)


# ---------------------------------------------------------------- not there in production

@pytest.mark.parametrize("flag", [None, "false", "1", "TRUE", "yes", ""])
def test_the_production_config_has_no_test_route(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv("HFC_ENABLE_TEST_MINTING", raising=False)
    else:
        monkeypatch.setenv("HFC_ENABLE_TEST_MINTING", flag)
    monkeypatch.setenv("HFC_AUTHOR_TEST_SECRET", SECRET)  # even with the secret set
    with TestClient(create_app()) as c:
        r = c.post("/api/test/session", json={}, headers={"Authorization": f"Bearer {SECRET}"})
    assert r.status_code == 404


def test_the_example_env_keeps_test_minting_off():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^HFC_ENABLE_TEST_MINTING=false$", text, re.M)


# ---------------------------------------------------------------- in test mode

def test_a_good_request_issues_a_restricted_test_session(test_mode):
    async def go(env: Env):
        r = await post(env, {"first_names": ["Mia"], "real_mode": "pretend_friend"})
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"ref", "identity", "ui_token", "test"} and body["test"] is True
        assert IDENTITY_RE.fullmatch(body["identity"])
        s = env.store.get(body["ref"])
        assert (s.kind, s.state, s.identity) == ("author_test", "issued", body["identity"])
        assert verify_ui_token(UI_SECRET, body["ui_token"]) == body["ref"]
        assert env.state.session_options(body["ref"]) == {"first_names": ("Mia",), "real_mode": "pretend_friend"}

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("token", [None, "wrong", SECRET + "x", SECRET.upper()])
def test_the_author_secret_is_required(test_mode, token):
    async def go(env: Env):
        r = await post(env, {}, token=token)
        assert r.status_code == 403 and r.text == ""
        assert env.state.registry.count() == 0

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("body", [
    {"first_names": ["Mia"], "real_mode": "tell_the_truth"},
    {"first_names": "Mia"}, {"first_names": ["Mia", 5]}, {"first_names": ["M1a"]}, {"first_names": ["<b>"]},
    {"first_names": ["a" * 31]}, {"first_names": ["A", "B", "C", "D", "E"]},
    {"first_names": [], "extra": 1}, [1, 2],
])
def test_bad_bodies_are_refused(test_mode, body):
    async def go(env: Env):
        assert (await post(env, body)).status_code == 400

    with running() as env:
        run(go(env))


@pytest.mark.parametrize("raw", [b"not json", b"{", ("{\"first_names\": [\"" + "a" * 2000 + "\"]}").encode()])
def test_malformed_or_oversized_bodies_are_refused(test_mode, raw):
    async def go(env: Env):
        assert (await post(env, raw=raw)).status_code == 400

    with running() as env:
        run(go(env))


def test_an_empty_body_uses_the_defaults(test_mode):
    async def go(env: Env):
        r = await post(env, raw=b"")
        assert r.status_code == 200
        assert env.state.session_options(r.json()["ref"])["real_mode"] == "keep_magic"

    with running() as env:
        run(go(env))


def test_a_short_secret_means_the_route_refuses(test_mode):
    async def go(env: Env):
        assert (await post(env, {}, token="short")).status_code == 503

    with running() as env:
        # Settings are a frozen dataclass; this test alone swaps in a too-short secret.
        object.__setattr__(env.state.settings, "author_test_secret", "short")
        run(go(env))


def test_first_names_stay_in_memory_and_leave_with_the_session(test_mode):
    async def go(env: Env):
        r = await post(env, {"first_names": ["Quillabelle"]})
        ref = r.json()["ref"]
        db = (env.state.settings.data_dir / "sessions.db").read_bytes()
        assert b"Quillabelle" not in db and b"quillabelle" not in db
        env.state.end_session(ref, "hangup")
        assert env.state.session_options(ref)["first_names"] == ()

    with running() as env:
        run(go(env))


def test_with_twilio_credentials_it_also_issues_the_same_restricted_voice_token(test_mode, monkeypatch):
    for k, v in FAKE_TWILIO.items():
        monkeypatch.setenv(k, v)

    async def go(env: Env):
        body = (await post(env, {})).json()
        p = jwt.decode(body["voice_token"], FAKE_TWILIO["TWILIO_API_KEY_SECRET"], algorithms=["HS256"])
        assert p["grants"] == {"identity": body["identity"],
                               "voice": {"outgoing": {"application_sid": FAKE_TWILIO["TWILIO_TWIML_APP_SID"]}}}

    with running() as env:
        run(go(env))


def test_no_other_module_builds_twilio_grants():
    offenders = [p.relative_to(ROOT).as_posix() for p in (ROOT / "server").rglob("*.py")
                 if p.name != "tokens.py" and re.search(r"AccessToken|VoiceGrant", p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_logs_label_the_test_path_and_hold_no_names(test_mode):
    class Cap(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    cap = Cap()
    hfc = logging.getLogger("hfc")
    old_level = hfc.level
    hfc.setLevel(logging.DEBUG)
    hfc.addHandler(cap)

    async def go(env: Env):
        await post(env, {"first_names": ["Quillabelle"]})
        await post(env, {}, token="wrong")

    try:
        with running() as env:
            run(go(env))
    finally:
        hfc.removeHandler(cap)
        hfc.setLevel(old_level)
    text = "\n".join(cap.lines)
    assert '"path":"author_test"' in text and '"outcome":"issued"' in text and '"outcome":"refused"' in text
    assert "Quillabelle" not in text and SECRET not in text


# ---------------------------------------------------------------- the eval harness gets past setup

def test_the_eval_driver_gets_a_session_and_the_ui_channel():
    from evals.driver import run_case
    case = {"id": "smoke", "steps": [{"btn": "on"}, {"btn": "off"}], "expect": {"ui_states_include": ["listening"]}}
    obs = run_case(case)
    assert not [e for e in obs.harness_errors if "/api/test/session" in e or "/twilio/voice" in e], obs.harness_errors
    assert "listening" in obs.ui_states   # the page authenticated by first message and the button worked
