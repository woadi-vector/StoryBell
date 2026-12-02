"""Config loader (task 1.3; R4.1, R3.8, R12.6, R17).

Loads config/timing.toml, prices.toml, guardian.toml, and judges.toml and refuses to start on
any rule violation. Secret checks report presence only (true or false), never values.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"

SPEECH_TIMEOUT_AUTO_MS = 3000  # Twilio's documented value for speechTimeout="auto"
SPEECH_TIMEOUT_RANGE = (600, 5000)
_STATUSES = {"unmeasured", "measured"}
_ENUMS = {
    "cr.interruptible": {"none", "dtmf", "speech", "any"},
    "cr.interruptSensitivity": {"high", "medium", "low"},
    "cr.reportInputDuringAgentSpeech": {"none", "dtmf", "speech", "any"},
}
REQUIRED_TIMING = {
    "cr": ["speechTimeout", "interruptible", "interruptSensitivity", "reportInputDuringAgentSpeech",
           "echoPromptFiltering"],
    "app": ["final_after_off_ms", "max_turn_ms", "idle_timeout_ms", "consecutive_recovery_limit",
            "tts_down_ms", "thinking_budget_ms", "model_ms", "lane3_ms", "first_audio_ms", "goodbye_ms",
            "max_reply_chars", "voice_token_ttl_s", "session_issue_ttl_s", "ui_token_ttl_s", "pin_window_s"],
}
SECRET_ENV_NAMES = [
    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_API_KEY_SID", "TWILIO_API_KEY_SECRET",
    "TWILIO_TWIML_APP_SID", "MODEL_API_KEY", "ELEVENLABS_API_KEY", "HFC_UI_TOKEN_SECRET",
    "HFC_AUTHOR_TEST_SECRET",
]


class ConfigError(ValueError):
    """A config file breaks a rule. The message names the key, never a secret."""


@dataclass(frozen=True)
class Timing:
    cr: dict[str, Any]
    app: dict[str, Any]
    status: dict[str, str] = field(repr=False)

    def speech_timeout_ms(self) -> int:
        v = self.cr["speechTimeout"]
        return SPEECH_TIMEOUT_AUTO_MS if v == "auto" else int(v)


@dataclass(frozen=True)
class Config:
    timing: Timing
    prices: dict[str, Any]
    guardian: dict[str, Any]
    judges: dict[str, Any]


def _read(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"missing config file: {path.name}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"invalid TOML in {path.name}") from e


def parse_timing(data: dict[str, Any]) -> Timing:
    values: dict[str, dict[str, Any]] = {"cr": {}, "app": {}}
    status: dict[str, str] = {}
    for section, keys in REQUIRED_TIMING.items():
        table = data.get(section, {})
        for key in keys:
            full = f"{section}.{key}"
            entry = table.get(key)
            if not isinstance(entry, dict) or "value" not in entry:
                raise ConfigError(f"timing: {full} is missing or has no value")
            st = entry.get("status")
            if st not in _STATUSES:
                raise ConfigError(f"timing: {full} needs status 'unmeasured' or 'measured'")
            if not str(entry.get("basis", "")).strip():
                raise ConfigError(f"timing: {full} needs a one-line basis")
            if st == "measured" and not str(entry.get("measurement", "")).strip():
                raise ConfigError(f"timing: {full} is 'measured' but names no measurement")
            if full in _ENUMS and entry["value"] not in _ENUMS[full]:
                raise ConfigError(f"timing: {full} must be one of {sorted(_ENUMS[full])}")
            values[section][key] = entry["value"]
            status[full] = st
    t = Timing(cr=values["cr"], app=values["app"], status=status)
    _check_timing_rules(t)
    return t


def _check_timing_rules(t: Timing) -> None:
    st = t.cr["speechTimeout"]
    if st != "auto":
        if not isinstance(st, int) or not (SPEECH_TIMEOUT_RANGE[0] <= st <= SPEECH_TIMEOUT_RANGE[1]):
            raise ConfigError("timing: cr.speechTimeout must be 'auto' or 600..5000 ms")
    if not isinstance(t.cr["echoPromptFiltering"], bool):
        raise ConfigError("timing: cr.echoPromptFiltering must be true or false")
    a = t.app
    for key, v in a.items():
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ConfigError(f"timing: app.{key} must be a positive integer")
    if a["final_after_off_ms"] <= t.speech_timeout_ms():
        raise ConfigError("timing: app.final_after_off_ms must be greater than cr.speechTimeout")
    total = a["final_after_off_ms"] + a["model_ms"] + a["lane3_ms"] + a["first_audio_ms"]
    if total > a["thinking_budget_ms"]:
        raise ConfigError(
            f"timing: final_after_off_ms + model_ms + lane3_ms + first_audio_ms = {total} "
            f"exceeds thinking_budget_ms = {a['thinking_budget_ms']}")


def parse_prices(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("cr_minute", "voice_sdk_minute", "tts_char"):
        if key not in data or "usd" not in data[key]:
            raise ConfigError(f"prices: {key}.usd is missing")
        v = data[key]["usd"]
        if v != "unverified" and (not isinstance(v, (int, float)) or v < 0):
            raise ConfigError(f"prices: {key}.usd must be a non-negative number or 'unverified'")
    if not data.get("checked"):
        raise ConfigError("prices: 'checked' date is missing")
    return data


def unverified_prices(prices: dict[str, Any]) -> list[str]:
    """Kinds the limiter must refuse for live billable calls until verified (R11)."""
    return [k for k, v in prices.items() if isinstance(v, dict) and v.get("usd") == "unverified"]


def parse_guardian(data: dict[str, Any]) -> dict[str, Any]:
    cats = data.get("lane2", {}).get("categories")
    if cats != ["sadness_or_worry", "safety"]:
        raise ConfigError("guardian: lane2.categories must be exactly ['sadness_or_worry', 'safety'] (R7.12)")
    labels = data.get("lane2", {}).get("labels", {})
    if set(labels) != set(cats):
        raise ConfigError("guardian: lane2.labels must cover exactly the two categories")
    if data.get("lane1", {}).get("harm_review_status") not in {"unreviewed", "reviewed"}:
        raise ConfigError("guardian: lane1.harm_review_status must be 'unreviewed' or 'reviewed' (R6.9)")
    if not data.get("notes", {}).get("template"):
        raise ConfigError("guardian: notes.template is missing")
    return data


JUDGE_ACCOUNTS = ("twilio", "kiroween")


def _parse_judge_account(name: str, data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError(f"judges: [{name}] must be a table")
    try:
        until = datetime.fromisoformat(data["access_until"])
    except (KeyError, ValueError, TypeError) as e:
        raise ConfigError(f"judges.{name}: access_until must be an ISO 8601 time with an offset") from e
    if until.tzinfo is None:
        raise ConfigError(f"judges.{name}: access_until needs a UTC offset")
    for key in ("session_minutes", "sessions_per_hour", "cr_minutes_per_day", "pin_max_failures",
                "pin_lockout_minutes"):
        v = data.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ConfigError(f"judges.{name}: {key} must be a positive integer")
    cap = data.get("window_usd_cap")
    if not isinstance(cap, (int, float)) or isinstance(cap, bool) or cap <= 0:
        raise ConfigError(f"judges.{name}: window_usd_cap must be a positive number")
    if not isinstance(data.get("hackathon"), str) or not data["hackathon"].strip():
        raise ConfigError(f"judges.{name}: hackathon must name the hackathon")
    return {**data, "access_until": until}


def parse_judges(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """One judge account per hackathon, each with its own caps and cutoff (author decision 2026-12-02)."""
    if set(data) != set(JUDGE_ACCOUNTS):
        raise ConfigError("judges: exactly the accounts " + ", ".join(JUDGE_ACCOUNTS) + " are required")
    return {name: _parse_judge_account(name, data[name]) for name in JUDGE_ACCOUNTS}

def load(config_dir: Path = CONFIG_DIR) -> Config:
    return Config(
        timing=parse_timing(_read(config_dir / "timing.toml")),
        prices=parse_prices(_read(config_dir / "prices.toml")),
        guardian=parse_guardian(_read(config_dir / "guardian.toml")),
        judges=parse_judges(_read(config_dir / "judges.toml")),
    )


def secret_presence(env: dict[str, str] | None = None) -> dict[str, bool]:
    """Report which secrets are set, as true/false only (R12.6). Never returns values."""
    env = os.environ if env is None else env
    return {name: bool(env.get(name, "").strip()) for name in SECRET_ENV_NAMES}
