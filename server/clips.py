"""Clip rotation (task 2.11; R10.4, R10.5, design 6.8).

Clip URLs follow `<clip_base>/<kind>__<n>.mp3` (evals/observation.py). A kind with more than one clip rotates per
session, so the same clip never plays twice in a row. The counts below are placeholders until task 3.5 writes
`characters/santa/lines.yaml`, which then decides them; R10.4 asks for 5 to 8 recovery clips.
"""
from __future__ import annotations

CLIP_COUNTS = {"recovery": 6, "safe": 3, "ask_again": 3}


def count(kind: str) -> int:
    return CLIP_COUNTS.get(kind, 1)


def next_index(kind: str, last: dict[str, int]) -> int:
    """The next clip number for `kind`, given the last number this session played (round robin, 1-based).
    Updates `last`. With two or more clips the result never equals the previous one."""
    n = count(kind)
    i = last.get(kind, 0) % n + 1
    last[kind] = i
    return i
