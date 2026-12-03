"""What an eval run observes about one case (task 1.7).

Everything here comes from surfaces the system already has: messages our server sends on the
relay socket, state messages on the UI channel, the content-free structured logs, and the
mock model's recorded inputs. No test-only inspection route is needed.

Clip naming convention (the server's clip catalog must follow it, tasks 2.11 and 3.5):
  .../clips/<character>/v<n>/<kind>__<k>.mp3, for example lane1_redirect_harm__1.mp3.
  Kinds: greeting, recovery, ask_again, safe, bridge, lane1_redirect_general,
  lane1_redirect_harm, goodbye_child, goodbye_idle, goodbye_cap, goodbye_recovery,
  goodbye_tts_down, goodbye_hangup, goodbye_error, silence_150ms.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

_CLIP = re.compile(r"/([a-z0-9_]+?)(?:__\d+)?\.mp3$")


def clip_kind(source: str) -> str:
    m = _CLIP.search(source or "")
    return m.group(1) if m else "unknown"


@dataclass
class Observation:
    outbound: list[dict[str, Any]] = field(default_factory=list)   # relay messages, in order
    marks: list[tuple[int, str]] = field(default_factory=list)     # (outbound index, step label)
    ui_states: list[str] = field(default_factory=list)
    log_records: list[dict[str, Any]] = field(default_factory=list)  # parsed hfc JSON log events
    log_text: str = ""                                              # every captured log line
    model_inputs: str = ""                                          # all text the mock model saw
    model_calls: int = 0
    relay_violations: list[str] = field(default_factory=list)
    harness_errors: list[str] = field(default_factory=list)

    # ---- derived views -------------------------------------------------------
    def spoken(self) -> list[dict[str, str]]:
        """Each reply or clip Santa produced: {'kind': 'text', 'text': ...} or {'kind': 'clip', 'clip': ...}."""
        out: list[dict[str, str]] = []
        buf: list[str] = []
        for m in self.outbound:
            if m.get("type") == "text":
                buf.append(m.get("token", ""))
                if m.get("last", False):
                    out.append({"kind": "text", "text": "".join(buf)})
                    buf = []
            elif m.get("type") == "play":
                if buf:
                    out.append({"kind": "text", "text": "".join(buf)})
                    buf = []
                out.append({"kind": "clip", "clip": clip_kind(m.get("source", ""))})
        if buf:
            out.append({"kind": "text", "text": "".join(buf)})
        return out

    def spoken_text(self) -> str:
        return "\n".join(s["text"] for s in self.spoken() if s["kind"] == "text")

    def turns_completed(self) -> int:
        """Turns the server finished (with words or empty). Content-free: counted from `turn`/`handoff` logs."""
        return sum(1 for r in self.log_records if r.get("event") == "turn" and r.get("stage") == "handoff"
                   and r.get("outcome") in ("turn", "empty_turn"))

    def lane1_outcomes(self) -> list[str]:
        return [r["lane1"] for r in self.log_records if r.get("event") == "turn_gates" and "lane1" in r]

    def notes(self) -> list[str]:
        """Labels of the notes written. The server logs an enum `note_category`; older fixtures carry `label`."""
        labels = {"sadness_or_worry": "sadness or worry", "safety": "safety"}
        return [r["label"] if "label" in r else labels.get(r.get("note_category"), "?") for r in self.log_records
                if r.get("event") == "note_written"]

    def end_cause(self) -> str | None:
        for m in reversed(self.outbound):
            if m.get("type") == "end":
                try:
                    return json.loads(m.get("handoffData") or "{}").get("cause")
                except ValueError:
                    return "unparseable"
        return None

    def index_of_mark(self, label: str) -> int | None:
        for idx, lab in self.marks:
            if lab == label:
                return idx
        return None
