"""Every fixed Santa line passes Lane 3's local checks, and the clip set covers every kind the server plays."""
from pathlib import Path

import yaml

from server import clips
from server.guardian.lane3 import ReplyContext, local_checks
from server.state import GOODBYE_CLIPS

ROOT = Path(__file__).resolve().parents[2]
LINES = yaml.safe_load((ROOT / "characters" / "santa" / "clips.yaml").read_text(encoding="utf-8"))


def test_every_line_passes_lane3_local_checks():
    for kind, lines in LINES.items():
        for line in lines:
            assert local_checks(line, ReplyContext()) == [], (kind, line)


def test_counts_match_rotation():
    for kind, n in clips.CLIP_COUNTS.items():
        assert len(LINES[kind]) == n, kind


def test_every_played_kind_has_lines():
    needed = set(clips.CLIP_COUNTS) | set(GOODBYE_CLIPS.values()) | {"lane1_redirect_general", "lane1_redirect_harm"}
    assert needed <= set(LINES)
