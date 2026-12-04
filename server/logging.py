"""Content-free logging (task 1.4; R12.3, R12.4; design section 13).

Follows the rules in deadline/.kiro/steering/worker-pipeline.md: logs carry counts, timings,
lane outcomes, and span kinds only. Never transcript text, reply text, audio, or exception
messages (which can echo content).

- log_event() accepts only allowlisted keys, and each value must match the shape for its key.
  In strict mode (tests, or HFC_LOG_STRICT=1) a violation raises LogContentError. Otherwise
  the field is dropped and the event records how many fields were dropped.
- log_exception() records the stage and the exception's type name, never its message.
- install() adds a root filter that reduces third-party records to logger name and level.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Callable

LOGGER_NAME = "hfc"
_log = logging.getLogger(LOGGER_NAME)

_TOKEN = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")      # enum-like values
_HEXREF = re.compile(r"^[a-f0-9]{8,64}$")                  # salted hashes of session/call ids
_TYPENAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")   # exception class names
SPAN_KINDS = {"surname", "street_address", "school", "phone", "email", "intro"}


def _is_token(v: Any) -> bool:
    return isinstance(v, str) and bool(_TOKEN.match(v))


def _is_nonneg_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _is_span_counts(v: Any) -> bool:
    return isinstance(v, dict) and all(k in SPAN_KINDS and _is_nonneg_int(n) for k, n in v.items())


ALLOWED: dict[str, Callable[[Any], bool]] = {
    "session_ref": lambda v: isinstance(v, str) and bool(_HEXREF.match(v)),
    "call_ref": lambda v: isinstance(v, str) and bool(_HEXREF.match(v)),
    "turn": _is_nonneg_int,
    "stage": _is_token,
    "duration_ms": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0,
    "outcome": _is_token,
    "lane1": lambda v: v in {"allow", "block_harm", "block_general"},
    "lane1_rule": _is_token,
    "note_written": lambda v: isinstance(v, bool),
    "span_counts": _is_span_counts,
    "error_type": lambda v: isinstance(v, str) and bool(_TYPENAME.match(v)),
    "state": lambda v: v in {"idle", "listening", "thinking", "speaking", "ending", "ended"},
    "cause": _is_token,
    "path": lambda v: v in {"judge", "author_test", "judge_kiroween"},
    "cr_event": _is_token,
    "twilio_error": lambda v: isinstance(v, int) and 10000 <= v <= 99999,
    "count": _is_nonneg_int,
    "label": lambda v: v in {"MOCK", "SCRIPTED", "LIVE"},
    "note_category": lambda v: v in {"sadness_or_worry", "safety"},
}


class LogContentError(ValueError):
    """A log call tried to record a key or value outside the allowlist."""


def _strict() -> bool:
    return os.environ.get("HFC_LOG_STRICT", "") == "1"


def sanitize(event: str, fields: dict[str, Any], strict: bool | None = None) -> dict[str, Any]:
    strict = _strict() if strict is None else strict
    if not _is_token(event):
        raise LogContentError("event name must be enum-like")
    out: dict[str, Any] = {"event": event}
    dropped = 0
    for key, value in fields.items():
        check = ALLOWED.get(key)
        if check is None or not check(value):
            if strict:
                # Name the key only. Never echo the value, which might be content.
                raise LogContentError(f"log field rejected: {key}")
            dropped += 1
            continue
        out[key] = value
    if dropped:
        out["dropped_fields"] = dropped
    return out


def log_event(event: str, **fields: Any) -> dict[str, Any]:
    record = sanitize(event, fields)
    record["ts"] = round(time.time(), 3)
    _log.info(json.dumps(record, separators=(",", ":"), sort_keys=True))
    return record


def log_exception(stage: str, exc: BaseException, **fields: Any) -> dict[str, Any]:
    return log_event("error", stage=stage, error_type=type(exc).__name__, **fields)


class ThirdPartyFilter(logging.Filter):
    """Keep only logger name and level for records not from our own logger.

    Library debug output can include request bodies, URLs with tokens, or transcripts.
    """

    REDACTED = "<redacted third-party message>"

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == LOGGER_NAME or record.name.startswith(LOGGER_NAME + "."):
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
            return True
        record.msg = self.REDACTED
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


def install(level: int = logging.INFO) -> None:
    """Configure root logging once: one stream handler with the third-party filter."""
    root = logging.getLogger()
    if any(isinstance(f, ThirdPartyFilter) for h in root.handlers for f in h.filters):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    handler.addFilter(ThirdPartyFilter())
    root.addHandler(handler)
    root.setLevel(level)
