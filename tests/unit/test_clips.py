"""Task 2.11: clip rotation (R10.4, R10.5)."""
from __future__ import annotations

from server import clips


def test_recovery_has_five_to_eight_clips():
    assert 5 <= clips.count("recovery") <= 8


def test_rotation_never_repeats_back_to_back_and_uses_every_clip():
    for kind in ("recovery", "safe", "ask_again"):
        last: dict[str, int] = {}
        seq = [clips.next_index(kind, last) for _ in range(3 * clips.count(kind))]
        assert all(a != b for a, b in zip(seq, seq[1:])), kind
        assert set(seq) == set(range(1, clips.count(kind) + 1)), kind


def test_kinds_rotate_independently():
    last: dict[str, int] = {}
    assert clips.next_index("recovery", last) == 1
    assert clips.next_index("safe", last) == 1
    assert clips.next_index("recovery", last) == 2


def test_single_clip_kinds_always_use_clip_one():
    last: dict[str, int] = {}
    assert [clips.next_index("silence_150ms", last) for _ in range(3)] == [1, 1, 1]
