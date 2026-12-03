"""Author-only reader for the M1 Lane 2 notes (task 2.7; R7.7). Run on the host that holds the data directory.

  .venv\\Scripts\\python.exe tools\\read_notes.py [--data-dir DIR]

Prints each unexpired note: its number, the date written, the date it expires, its category, and its fixed
text. Expired notes are deleted first (R7.8). There is no route for notes, so the child's page cannot read
them; this file-level reader is the only way to see them in M1. The parent view is M2.

M1 notes come only from synthetic or adult test audio (R7.9, R15.4). A note is not a monitoring, diagnostic,
or reporting record.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import config as cfg  # noqa: E402
from server.notes import NoteStore, NoteStoreError  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="read_notes")
    ap.add_argument("--data-dir", default=os.environ.get("HFC_DATA_DIR") or str(cfg.ROOT / "data"))
    args = ap.parse_args(argv)
    path = Path(args.data_dir) / "notes.db"
    if not path.is_file():
        print("no notes store")
        return 0
    g = cfg.load().guardian
    try:
        notes = NoteStore(path, g["notes"], g["lane2"]["labels"]).list()
    except NoteStoreError as e:
        print(f"notes store unreadable ({e})")
        return 1
    if not notes:
        print("no notes")
    for n in notes:
        day = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
        print(f"#{n.id}  written {day(n.created_at)}  expires {day(n.expires_at)}  [{n.category}]  {n.text}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
