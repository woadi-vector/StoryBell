"""Tests for tools/precommit_check.py.

Uses a made-up test name ("alpha-bravo-charlie" plus the single word "delta"), never the
real private name, so this file itself passes the check.
"""
import hashlib
import re

from tools.precommit_check import Rules, check_files, contains_blocked_name, load_rules, path_problem


def _rules(*names: str) -> Rules:
    norm = {"".join(re.findall(r"[a-z0-9]+", n.lower())) for n in names}
    return Rules(
        max_words=3,
        name_lengths=tuple(sorted({len(n) for n in norm})),
        name_hashes=frozenset(hashlib.sha256(n.encode()).hexdigest() for n in norm),
        name_exempt=frozenset({"BRIEF.md"}),
        blocked_prefixes=("reference/", "guardian-private/", "data/", ".venv/"),
        env_pattern=re.compile(r"^\.env(\..+)?$"),
        allowed_env=frozenset({".env.example"}),
    )


R = _rules("alpha-bravo-charlie", "delta")


def test_whole_hyphenated_token():
    assert contains_blocked_name("see alpha-bravo-charlie for details", R)


def test_split_words_spaces_underscores_camel():
    for s in ("alpha bravo charlie", "alpha_bravo_charlie", "AlphaBravoCharlie", "ALPHA BRAVO CHARLIE"):
        assert contains_blocked_name(s, R), s


def test_inside_paths_and_urls():
    for s in ("../reference/alpha-bravo-charlie/src/x.ts",
              "https://github.com/someone/alpha-bravo-charlie/blob/main/a.md",
              "C:\\code\\alpha_bravo_charlie\\file.py"):
        assert contains_blocked_name(s, R), s


def test_single_word_name():
    assert contains_blocked_name("the delta assistant", R)
    assert contains_blocked_name("delta/avatar.tsx", R)


def test_glued_onto_other_words():
    for s in ("src/components/DeltaAvatar.tsx", "lib/delta-mood.ts", "myAlphaBravoCharlieRepo", "xalphabravocharliex"):
        assert contains_blocked_name(s, R), s


def test_unrelated_text_passes():
    for s in ("alpha bravo", "bravo charlie alpha", "alphabet bravery charlies", "the author's private assistant project"):
        assert not contains_blocked_name(s, R), s


def test_blocked_paths_and_env_files():
    assert path_problem("reference/x.md", R)
    assert path_problem("guardian-private/lane1_floor.yaml", R)
    assert path_problem("data/usage.db", R)
    assert path_problem(".venv/Scripts/python.exe", R)
    assert path_problem(".env", R)
    assert path_problem("deploy/.env.production", R)
    assert path_problem(".env.example", R) is None
    assert path_problem("server/app.py", R) is None


def test_check_files_reports_reason_not_text_and_honors_exemption():
    files = {
        "BRIEF.md": b"mentions delta once",
        "docs/a.md": b"mentions delta here",
        "docs/b.md": b"clean",
        "clip.mp3": bytes([0xFF, 0xFB, 0x90, 0x00]),
        "data/usage.db": b"",
    }
    problems = dict(check_files(files, R))
    assert "BRIEF.md" not in problems
    assert problems["docs/a.md"] == "contains the private project's name"
    assert "docs/b.md" not in problems
    assert "clip.mp3" not in problems
    assert problems["data/usage.db"].startswith("blocked path")


def test_repo_config_loads():
    rules = load_rules()
    assert rules.max_words >= 3
    assert len(rules.name_hashes) == 2
    assert len(rules.name_lengths) == 2
    assert "HolidayFigureChat-Kiro-Start.md" in rules.name_exempt
