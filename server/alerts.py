"""Content-free alerts to the author (author decision 2026-12-03).

An alert is an event name from a fixed list and a UTC timestamp. Nothing else: no session reference, no
category, no words. Alerts are appended to `alerts.jsonl` in the data directory.

They reach the author through the same channel as the uptime alert (task 5.2): the external uptime monitor
that checks `/healthz` also checks `GET /alertz`, which answers 503 while any alert is recorded and 200
otherwise. `/alertz` needs `Authorization: Bearer <HFC_ALERT_TOKEN>`; without that header, or with no token
configured, it answers 404, so the public cannot learn that anything happened. `/healthz` stays a plain
liveness check, so an alert never makes the host restart the machine.

The author reads and clears alerts on the host with `tools/read_alerts.py`.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

EVENTS = frozenset({"note_write_failed"})


class AlertError(RuntimeError):
    """The alert log could not be written or read."""


class AlertLog:
    def __init__(self, path: str | Path, clock=time.time):
        self.path = Path(path)
        self._clock = clock

    def record(self, event: str) -> dict[str, str]:
        if event not in EVENTS:
            raise ValueError("unknown alert event")
        entry = {"event": event, "ts": datetime.fromtimestamp(self._clock(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, separators=(",", ":"), sort_keys=True) + "\n")
        except OSError as e:
            raise AlertError(type(e).__name__) from None
        return entry

    def list(self) -> list[dict[str, str]]:
        if not self.path.is_file():
            return []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError as e:
            raise AlertError(type(e).__name__) from None
        out = []
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("event") in EVENTS and isinstance(d.get("ts"), str):
                out.append({"event": d["event"], "ts": d["ts"]})
        return out

    def clear(self) -> int:
        n = len(self.list())
        try:
            self.path.unlink(missing_ok=True)
        except OSError as e:
            raise AlertError(type(e).__name__) from None
        return n
