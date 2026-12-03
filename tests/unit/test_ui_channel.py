"""Task 2.4: UI channel tokens and strict message parsing (R19.4; isolation test 8, unit part)."""
import json

import pytest

from server import ui_channel as U

SECRET = "unit-test-secret-not-real-0123456789"
REF = "ab" * 16


def frame(obj):
    return {"type": "websocket.receive", "text": obj if isinstance(obj, str) else json.dumps(obj)}


def test_token_round_trip():
    t = U.mint_ui_token(SECRET, REF, 120, now=1000)
    assert U.verify_ui_token(SECRET, t, now=1050) == REF


@pytest.mark.parametrize("case", ["wrong_secret", "expired", "tampered_ref", "tampered_expiry", "tampered_mac",
                                  "truncated", "extra_part", "empty", "none", "number", "huge"])
def test_bad_tokens_are_refused(case):
    t = U.mint_ui_token(SECRET, REF, 120, now=1000)
    ref, exp, mac = t.split(".")
    secret, now, tok = SECRET, 1050, t
    if case == "wrong_secret":
        secret = "another-secret-not-real-0123456789"
    elif case == "expired":
        now = 1121
    elif case == "tampered_ref":
        tok = f"{'cd' * 16}.{exp}.{mac}"
    elif case == "tampered_expiry":
        tok = f"{ref}.{int(exp) + 1000}.{mac}"
    elif case == "tampered_mac":
        tok = f"{ref}.{exp}.{'0' * 64}"
    elif case == "truncated":
        tok = t[:-1]
    elif case == "extra_part":
        tok = t + ".x"
    elif case == "empty":
        tok = ""
    elif case == "none":
        tok = None
    elif case == "number":
        tok = 12345
    elif case == "huge":
        tok = "a" * 5000
    assert U.verify_ui_token(secret, tok, now=now) is None


def test_a_missing_or_short_secret_refuses_everything():
    t = U.mint_ui_token(SECRET, REF, 120, now=1000)
    for s in (None, "", "short"):
        assert U.verify_ui_token(s, t, now=1050) is None
    with pytest.raises(U.UiChannelError):
        U.mint_ui_token("short", REF, 120)
    with pytest.raises(U.UiChannelError):
        U.mint_ui_token(SECRET, "not-a-ref", 120)
    with pytest.raises(U.UiChannelError):
        U.mint_ui_token(SECRET, REF, 0)


def test_token_is_bound_to_its_session():
    other = "cd" * 16
    a, b = U.mint_ui_token(SECRET, REF, 120, now=1000), U.mint_ui_token(SECRET, other, 120, now=1000)
    assert U.verify_ui_token(SECRET, a, now=1001) == REF
    assert U.verify_ui_token(SECRET, b, now=1001) == other
    assert a != b


@pytest.mark.parametrize("msg,expected", [
    ({"t": "btn", "v": "on"}, ("btn", "on")),
    ({"t": "btn", "v": "off"}, ("btn", "off")),
    ({"t": "hangup"}, ("hangup", None)),
])
def test_the_only_messages_accepted(msg, expected):
    assert U.parse_client_message(frame(msg)) == expected


@pytest.mark.parametrize("bad", [
    {"t": "btn", "v": "ON"}, {"t": "btn", "v": True}, {"t": "btn", "v": 1}, {"t": "btn"}, {"t": "btn", "v": "on", "x": 1},
    {"t": "hangup", "v": "now"}, {"t": "state", "v": "idle"}, {"t": "say", "v": "hello santa"}, {"t": "text", "text": "hi"},
    {"t": "btn", "v": "on", "text": "i am five"}, {"v": "on"}, {"t": ["btn"], "v": "on"}, {"t": "btn", "v": ["on"]},
    [], "btn", 5, None, "not json{", "", '{"t":"btn","v":"on"} trailing', '{"t":"hangup"}\n{"t":"hangup"}',
])
def test_everything_else_is_refused(bad):
    assert U.parse_client_message(frame(bad if isinstance(bad, str) else json.dumps(bad))) is None


def test_oversize_and_binary_frames_are_refused():
    ok = json.dumps({"t": "btn", "v": "on"})
    assert U.parse_client_message(frame(ok)) is not None
    padded = json.dumps({"t": "btn", "v": "on", "pad": "x" * 100})
    assert len(padded.encode()) > 64 and U.parse_client_message(frame(padded)) is None
    exactly = '{"t":"hangup"}' + " " * (64 - len('{"t":"hangup"}'))
    assert len(exactly.encode()) == 64 and U.parse_client_message(frame(exactly)) == ("hangup", None)
    assert U.parse_client_message(frame(exactly + " ")) is None  # 65 bytes
    assert U.parse_client_message({"type": "websocket.receive", "bytes": b'{"t":"hangup"}'}) is None
    assert U.parse_client_message({"type": "websocket.receive"}) is None
    # Multi-byte text is measured in bytes, not characters.
    assert U.parse_client_message(frame('{"t":"hangup"}' + "\u00e9" * 25)) is None


def test_auth_message_parsing():
    tok = U.mint_ui_token(SECRET, REF, 120, now=1000)
    assert U.parse_auth_message(frame({"t": "auth", "v": tok})) == tok
    assert len(json.dumps({"t": "auth", "v": tok}).encode()) <= U.MAX_AUTH_BYTES
    for bad in ({"t": "auth"}, {"t": "auth", "v": tok, "x": 1}, {"t": "btn", "v": tok}, {"t": "auth", "v": 1},
                {"t": "auth", "v": "x" * 200}, [tok], tok, "{"):
        assert U.parse_auth_message(frame(bad if isinstance(bad, str) else json.dumps(bad))) is None
    assert U.parse_auth_message({"type": "websocket.receive", "bytes": b"x"}) is None


def test_state_message_is_reexported_and_enum_only():
    assert json.loads(U.state_message("listening")) == {"t": "state", "v": "listening"}
    with pytest.raises(ValueError):
        U.state_message("hello")
