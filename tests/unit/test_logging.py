"""Task 1.4: content-free logging."""
import json
import logging

import pytest

from server import logging as hlog

CANARY = "my name is Pumpernickel Quill and I live on Maple Street"


def test_allowed_fields_pass():
    rec = hlog.sanitize("turn_done", {"turn": 3, "stage": "lane3", "duration_ms": 41.5, "lane1": "allow",
                                      "note_written": False, "span_counts": {"phone": 1}}, strict=True)
    assert rec["turn"] == 3 and rec["lane1"] == "allow"


@pytest.mark.parametrize("key,value", [
    ("transcript", CANARY),            # unknown key
    ("outcome", CANARY),               # free text in an enum field
    ("stage", "Lane 3!"),              # not enum-shaped
    ("span_counts", {"name_text": 1}), # unknown span kind
    ("error_type", "ValueError: " + CANARY),
    ("session_ref", "not-a-hash"),
    ("note_written", "yes"),
])
def test_strict_mode_rejects_and_never_echoes_value(key, value):
    with pytest.raises(hlog.LogContentError) as e:
        hlog.sanitize("x", {key: value}, strict=True)
    assert CANARY not in str(e.value)
    assert key in str(e.value)


def test_production_mode_drops_bad_fields():
    rec = hlog.sanitize("x", {"turn": 1, "transcript": CANARY, "outcome": CANARY}, strict=False)
    assert rec == {"event": "x", "turn": 1, "dropped_fields": 2}


def test_log_exception_records_type_only(caplog, monkeypatch):
    monkeypatch.setenv("HFC_LOG_STRICT", "1")
    caplog.set_level(logging.INFO, logger=hlog.LOGGER_NAME)
    try:
        raise RuntimeError(CANARY)
    except RuntimeError as exc:
        hlog.log_exception("model", exc)
    out = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in out
    assert CANARY not in out
    assert json.loads(caplog.records[-1].getMessage())["stage"] == "model"


def test_third_party_records_are_reduced():
    f = hlog.ThirdPartyFilter()
    rec = logging.LogRecord("httpx", logging.DEBUG, __file__, 1, "POST body=%s", (CANARY,), None)
    assert f.filter(rec)
    assert rec.getMessage() == hlog.ThirdPartyFilter.REDACTED
    assert CANARY not in rec.getMessage()


def test_third_party_exception_text_is_dropped():
    f = hlog.ThirdPartyFilter()
    try:
        raise ValueError(CANARY)
    except ValueError:
        import sys
        rec = logging.LogRecord("twilio.http_client", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    f.filter(rec)
    assert rec.exc_info is None
    formatted = logging.Formatter("%(message)s").format(rec)
    assert CANARY not in formatted
