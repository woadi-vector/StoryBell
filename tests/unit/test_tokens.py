"""Task 2.1: Voice token minting (R1.1, R1.9). Fake credentials only; no network, no Twilio call."""
import inspect
import time

import jwt
import pytest

from server import config as cfg
from server import tokens

FAKE_ENV = {
    "TWILIO_ACCOUNT_SID": "AC" + "0" * 32,
    "TWILIO_API_KEY_SID": "SK" + "1" * 32,
    "TWILIO_API_KEY_SECRET": "fake-secret-for-tests-only-0123456789",
    "TWILIO_TWIML_APP_SID": "AP" + "2" * 32,
}
IDENTITY = "c" + "ab12" * 5 + "ab"


def _decode(token):
    return jwt.decode(token, FAKE_ENV["TWILIO_API_KEY_SECRET"], algorithms=["HS256"], options={"verify_aud": False})


def test_identity_constant_matches_shape():
    assert tokens.IDENTITY_RE.fullmatch(IDENTITY)


def test_grant_is_outgoing_to_our_app_only_and_incoming_disabled():
    p = _decode(tokens.mint_voice_token(IDENTITY, env=FAKE_ENV))
    grants = p["grants"]
    assert set(grants) == {"identity", "voice"}  # no video, chat, sync, or other grant
    voice = grants["voice"]
    assert voice["outgoing"]["application_sid"] == FAKE_ENV["TWILIO_TWIML_APP_SID"]
    # The Twilio SDK writes an "incoming" block only when incoming_allow is True, so with
    # incoming_allow=False the key is absent, which is Twilio's disabled state.
    assert "incoming" not in voice
    assert set(voice) == {"outgoing"}  # no push credential, no extra scope
    assert set(voice["outgoing"]) == {"application_sid"}


def test_ttl_comes_from_config():
    p = _decode(tokens.mint_voice_token(IDENTITY, env=FAKE_ENV))
    ttl = int(cfg.load().timing.app["voice_token_ttl_s"])
    assert ttl <= 120
    assert p["exp"] - p["nbf"] == ttl
    assert abs(p["nbf"] - time.time()) < 10


def test_identity_and_issuer_shape():
    p = _decode(tokens.mint_voice_token(IDENTITY, env=FAKE_ENV))
    assert p["grants"]["identity"] == IDENTITY
    assert p["iss"] == FAKE_ENV["TWILIO_API_KEY_SID"]
    assert p["sub"] == FAKE_ENV["TWILIO_ACCOUNT_SID"]


@pytest.mark.parametrize("bad", ["", "client:" + IDENTITY, "Jane Doe", "jane@example.com", "c" + "g" * 22,
                                 IDENTITY + "0", "5551234567", None, 7])
def test_identity_must_be_opaque(bad):
    with pytest.raises(tokens.TokenError, match="opaque"):
        tokens.mint_voice_token(bad, env=FAKE_ENV)


def test_missing_env_names_variables_only():
    env = dict(FAKE_ENV)
    del env["TWILIO_API_KEY_SECRET"]
    with pytest.raises(tokens.TokenError) as e:
        tokens.mint_voice_token(IDENTITY, env=env)
    assert "TWILIO_API_KEY_SECRET" in str(e.value)
    for v in env.values():
        assert v not in str(e.value)


def test_public_minter_takes_no_grant_arguments():
    params = set(inspect.signature(tokens.mint_voice_token).parameters)
    assert params == {"identity", "env"}
    public = [n for n, f in inspect.getmembers(tokens, inspect.isfunction)
              if not n.startswith("_") and f.__module__ == tokens.__name__]
    assert public == ["mint_voice_token"]


def test_secret_does_not_appear_in_token():
    t = tokens.mint_voice_token(IDENTITY, env=FAKE_ENV)
    assert FAKE_ENV["TWILIO_API_KEY_SECRET"] not in t
