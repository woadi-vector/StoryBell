"""Print the SHA-256 of the private Lane 1 floor file, for pinning in config/guardian.toml (task 2.6).

  .venv\\Scripts\\python.exe tools\\floor_hash.py [path]

Prints the hash and whether it matches the current pin. Never prints the file's contents.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import config as cfg  # noqa: E402
from server.guardian.lane1 import sha256_file  # noqa: E402


def main(argv: list[str]) -> int:
    g = cfg.load().guardian["lane1"]
    private_dir = Path(os.environ.get("HFC_GUARDIAN_PRIVATE_DIR") or cfg.ROOT / "guardian-private")
    path = Path(argv[0]) if argv else private_dir / g.get("private_floor_file", "lane1_floor.yaml")
    if not path.is_file():
        print("floor file not found")
        return 1
    h = sha256_file(path)
    pin = (g.get("private_floor_sha256") or "").lower()
    print(h)
    print("matches the pin in config/guardian.toml" if h == pin else "DOES NOT match the pin in config/guardian.toml")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
