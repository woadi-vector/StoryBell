"""Runtime settings for the HTTP and WebSocket layer (task 2.3).

Secrets are read from the environment here and nowhere else in the request path. Nothing in
this module logs or returns a value. `ready` is the fail-closed switch: with no auth token or
no public origin, every signed endpoint refuses, because it cannot tell Twilio from anyone else.

The greeting, voice, and goodbye URL come from environment variables for now. Task 3.5 (lines),
3.6 (voice selection, `character.toml`), and 3.8 (the goodbye Asset URL) replace them with the
files those tasks create.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from server import config as cfg

DEFAULT_GOODBYE_WAIT_S = 6.0  # timing.toml app.goodbye_ms; overridden from config in from_env


def _origin_ok(value: str | None) -> bool:
    if not value:
        return False
    p = urlsplit(value)
    return p.scheme == "https" and bool(p.hostname) and p.path in ("", "/") and not (p.query or p.fragment or p.username)


@dataclass(frozen=True)
class Settings:
    auth_token: str | None
    public_base: str | None          # https origin Twilio calls, e.g. https://storybell.example
    goodbye_url: str | None          # https URL of the goodbye clip (Twilio Asset)
    greeting: str | None
    voice: str | None
    data_dir: Path
    goodbye_wait_s: float = DEFAULT_GOODBYE_WAIT_S
    setup_timeout_s: float = 10.0
    max_message_bytes: int = 65536
    max_form_bytes: int = 16384
    max_junk_messages: int = 50
    ui_token_secret: str | None = None
    ui_token_ttl_s: int = 120
    ui_auth_timeout_s: float = 2.0      # author decision 2026-12-02: the token must arrive within 2 s
    final_after_off_s: float = 1.5      # timing.app.final_after_off_ms
    max_turn_s: float = 30.0            # timing.app.max_turn_ms
    guardian_private_dir: Path | None = None   # HFC_GUARDIAN_PRIVATE_DIR; holds the private Lane 1 floor
    live: bool = False                  # configured for real Twilio calls: the private floor is mandatory
    alert_token: str | None = None      # HFC_ALERT_TOKEN, for GET /alertz (the uptime monitor)
    clip_base: str | None = None        # https base of the clip set; clips are <clip_base>/<kind>__<n>.mp3
    lane3_timeout_s: float = 2.0        # timing.app.lane3_ms
    model_timeout_s: float = 5.0        # timing.app.model_ms
    thinking_budget_s: float = 11.5     # timing.app.thinking_budget_ms: a regeneration starts only if it fits
    max_reply_chars: int = 160          # timing.app.max_reply_chars
    real_mode: str = "keep_magic"       # R9.4; parent choice is M2; from characters/santa/character.toml
    author_test_secret: str | None = None   # HFC_AUTHOR_TEST_SECRET, for the test-mode route (task 2.12a)
    session_issue_ttl_s: float = 120.0  # timing.app.session_issue_ttl_s
    idle_timeout_s: float = 90.0        # timing.app.idle_timeout_ms: no Turn started (R16.3)
    consecutive_recovery_limit: int = 3  # timing.app.consecutive_recovery_limit (R10.8)
    tts_down_s: float = 8.0             # timing.app.tts_down_ms (R10.7)
    session_max_s: float = 0.0          # judges.toml session_minutes: a call ends with the cap goodbye (0 = off)
    spoken_lines: bool = False          # HFC_SPOKEN_LINES: fixed lines spoken via TTS after Lane 3 (server/spoken_lines.py)

    @property
    def ready(self) -> bool:
        """True only when Twilio's signature can actually be checked."""
        return bool(self.auth_token) and _origin_ok(self.public_base)

    def clip_url(self, kind: str, n: int = 1) -> str | None:
        """The URL of one clip, following the naming convention in evals/observation.py."""
        return f"{self.clip_base}/{kind}__{n}.mp3" if self.clip_base else None

    @property
    def ui_ready(self) -> bool:
        return bool(self.ui_token_secret) and len(self.ui_token_secret) >= 16

    @property
    def public_origin(self) -> str:
        assert self.public_base
        return self.public_base.rstrip("/")

    @property
    def relay_urls(self) -> tuple[str, str]:
        """The URL Twilio signs for the relay handshake. wss is what the mock uses; https is the other
        form Twilio might use. Which one is real is a live check (C-checks). Both need our auth token."""
        host = self.public_origin.removeprefix("https://")
        return (f"wss://{host}/relay", f"https://{host}/relay")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        app = cfg.load().timing.app
        wait = float(app["goodbye_ms"]) / 1000.0
        data_dir = Path(e.get("HFC_DATA_DIR") or "data")
        if not data_dir.is_absolute():
            data_dir = cfg.ROOT / data_dir
        private_dir = Path(e.get("HFC_GUARDIAN_PRIVATE_DIR") or "guardian-private")
        if not private_dir.is_absolute():
            private_dir = cfg.ROOT / private_dir
        # Hosts without secret files can pass the floor as base64 in HFC_LANE1_FLOOR_B64 (2026-12-04). It is
        # written to a runtime folder outside the repo tree; load_lane1 still checks it against the pinned SHA-256.
        floor_b64 = (e.get("HFC_LANE1_FLOOR_B64") or "").strip()
        if floor_b64 and not (private_dir / "lane1_floor.yaml").is_file():
            import base64
            import tempfile
            private_dir = Path(tempfile.gettempdir()) / "hfc-guardian-private"
            private_dir.mkdir(mode=0o700, exist_ok=True)
            (private_dir / "lane1_floor.yaml").write_bytes(base64.b64decode(floor_b64))
        auth, public = e.get("TWILIO_AUTH_TOKEN") or None, e.get("HFC_PUBLIC_URL") or None
        return cls(
            auth_token=auth,
            public_base=public,
            goodbye_url=e.get("HFC_GOODBYE_URL") or None,
            greeting=e.get("HFC_GREETING") or None,
            voice=e.get("HFC_VOICE") or None,
            data_dir=data_dir,
            goodbye_wait_s=wait,
            ui_token_secret=e.get("HFC_UI_TOKEN_SECRET") or None,
            ui_token_ttl_s=int(app["ui_token_ttl_s"]),
            final_after_off_s=float(app["final_after_off_ms"]) / 1000.0,
            max_turn_s=float(app["max_turn_ms"]) / 1000.0,
            guardian_private_dir=private_dir,
            live=bool(auth) and _origin_ok(public),
            alert_token=e.get("HFC_ALERT_TOKEN") or None,
            clip_base=(e.get("HFC_CLIP_BASE") or "").rstrip("/") or None,
            lane3_timeout_s=float(app["lane3_ms"]) / 1000.0,
            model_timeout_s=float(app["model_ms"]) / 1000.0,
            thinking_budget_s=float(app["thinking_budget_ms"]) / 1000.0,
            max_reply_chars=int(app["max_reply_chars"]),
            author_test_secret=e.get("HFC_AUTHOR_TEST_SECRET") or None,
            session_issue_ttl_s=float(app["session_issue_ttl_s"]),
            idle_timeout_s=float(app["idle_timeout_ms"]) / 1000.0,
            consecutive_recovery_limit=int(app["consecutive_recovery_limit"]),
            tts_down_s=float(app["tts_down_ms"]) / 1000.0,
            session_max_s=float(cfg.load().judges["kiroween"]["session_minutes"]) * 60.0,
            spoken_lines=e.get("HFC_SPOKEN_LINES", "").strip().lower() == "true",
        )

    @classmethod
    def from_test_deps(cls, deps: Any) -> "Settings":
        """Settings from the eval harness's TestDeps (duck-typed, so the server never imports evals).
        Test values are fake and labeled as such; the greeting and voice are placeholders."""
        extra = getattr(deps, "extra", None) or {}
        return cls(
            auth_token=deps.auth_token,
            public_base=deps.public_base,
            goodbye_url=deps.clip_base.rstrip("/") + "/goodbye.mp3",
            greeting=extra.get("greeting", "Ho ho ho! This is a test greeting."),
            voice=extra.get("voice", "test-voice-v4_turbo"),
            data_dir=Path(deps.data_dir),
            goodbye_wait_s=float(extra.get("goodbye_wait_s", 0.05)),
            setup_timeout_s=float(extra.get("setup_timeout_s", 2.0)),
            ui_token_secret=extra.get("ui_token_secret", "test-ui-secret-not-real-0123456789"),
            ui_auth_timeout_s=float(extra.get("ui_auth_timeout_s", 2.0)),
            final_after_off_s=float(extra.get("final_after_off_s", 0.15)),
            max_turn_s=float(extra.get("max_turn_s", 5.0)),
            guardian_private_dir=Path(extra["guardian_private_dir"]) if extra.get("guardian_private_dir") else None,
            live=False,  # test and eval servers are never live, even with a fake auth token
            alert_token=extra.get("alert_token"),
            clip_base=deps.clip_base.rstrip("/"),
            lane3_timeout_s=float(extra.get("lane3_timeout_s", 0.5)),
            model_timeout_s=float(extra.get("model_timeout_s", 0.5)),
            author_test_secret=getattr(deps, "author_test_secret", None),
            idle_timeout_s=float(extra.get("idle_timeout_s", 90.0)),
            consecutive_recovery_limit=int(extra.get("consecutive_recovery_limit", 3)),
            tts_down_s=float(extra.get("tts_down_s", 8.0)),
        )
