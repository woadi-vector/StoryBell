"""Author-only reader for content-free alerts (author decision 2026-12-03). Run on the host.

  .venv\\Scripts\\python.exe tools\\read_alerts.py [--data-dir DIR] [--clear]

Prints each alert's event name and UTC time. `--clear` removes them, so `/alertz` returns to 200.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import config as cfg  # noqa: E402
from server.alerts import AlertError, AlertLog  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="read_alerts")
    ap.add_argument("--data-dir", default=os.environ.get("HFC_DATA_DIR") or str(cfg.ROOT / "data"))
    ap.add_argument("--clear", action="store_true")
    args = ap.parse_args(argv)
    log = AlertLog(Path(args.data_dir) / "alerts.jsonl")
    try:
        alerts = log.list()
        for a in alerts:
            print(f"{a['ts']}  {a['event']}")
        if not alerts:
            print("no alerts")
        if args.clear:
            print(f"cleared {log.clear()}")
    except AlertError as e:
        print(f"alert log unreadable ({e})")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
