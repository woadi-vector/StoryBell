"""Pre-commit check (task 1.1; R20.5, R20.6, R12.6).

Rejects a commit when a staged path is blocked (reference clones, private Lane 1 files,
local data, the venv, secret env files) or when a staged text file contains the private
reference project's name. The name is matched by hash, so the literal never appears in the
repository. See config/precommit.toml.

Usage:
  python tools/precommit_check.py            check staged files (the git hook runs this)
  python tools/precommit_check.py --all      check every tracked file (task 7.4 runs this)

Output names files and the reason only. It never prints matched text.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "precommit.toml"
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Rules:
    max_words: int
    name_lengths: tuple[int, ...]
    name_hashes: frozenset[str]
    name_exempt: frozenset[str]
    blocked_prefixes: tuple[str, ...]
    env_pattern: re.Pattern[str]
    allowed_env: frozenset[str]


def load_rules(path: Path = CONFIG) -> Rules:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Rules(
        max_words=int(data["max_words"]),
        name_lengths=tuple(sorted({int(n) for n in data["blocked_name_lengths"]})),
        name_hashes=frozenset(h.lower() for h in data["blocked_name_hashes"]),
        name_exempt=frozenset(data.get("name_check_exempt", [])),
        blocked_prefixes=tuple(data["blocked_path_prefixes"]),
        env_pattern=re.compile(data["blocked_env_pattern"]),
        allowed_env=frozenset(data.get("allowed_env_files", [])),
    )


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def contains_blocked_name(text: str, rules: Rules) -> bool:
    """True if a blocked name appears in the text, in any separator style.

    Lowercasing and keeping only [a-z0-9] words means hyphens, underscores, spaces, slashes,
    dots, and URL punctuation all separate words, and camel case collapses into one word.
    For each run of up to max_words consecutive words, the words are joined and every
    window of each blocked name length is hashed. That catches the name whole, split,
    inside a path or URL, and glued onto other words (for example a component file name).
    """
    words = _WORD.findall(text.lower())
    n = len(words)
    for i in range(n):
        joined = "".join(words[i:i + rules.max_words])
        for length in rules.name_lengths:
            # Windows must start inside words[i]; later starts are covered by later i.
            for start in range(min(len(words[i]), len(joined) - length + 1)):
                if _sha(joined[start:start + length]) in rules.name_hashes:
                    return True
    return False


def path_problem(path: str, rules: Rules) -> str | None:
    p = path.replace("\\", "/")
    for prefix in rules.blocked_prefixes:
        if p == prefix.rstrip("/") or p.startswith(prefix) or f"/{prefix}" in f"/{p}":
            return f"blocked path ({prefix})"
    name = p.rsplit("/", 1)[-1]
    if rules.env_pattern.match(name) and name not in rules.allowed_env:
        return "secret env file"
    return None


def check_files(files: dict[str, bytes | None], rules: Rules) -> list[tuple[str, str]]:
    """files maps path -> content (None if unreadable). Returns (path, reason) problems."""
    problems: list[tuple[str, str]] = []
    for path, content in sorted(files.items()):
        reason = path_problem(path, rules)
        if reason:
            problems.append((path, reason))
            continue
        if path.replace("\\", "/") in rules.name_exempt or content is None:
            continue
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            continue  # binary (audio, images): no meaningful name text
        if contains_blocked_name(text, rules) or contains_blocked_name(path, rules):
            problems.append((path, "contains the private project's name"))
    return problems


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def staged_files() -> dict[str, bytes | None]:
    names = [n for n in _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0") if n]
    out: dict[str, bytes | None] = {}
    for n in names:
        try:
            out[n] = _git("show", f":{n}")
        except subprocess.CalledProcessError:
            out[n] = None
    return out


def tracked_files() -> dict[str, bytes | None]:
    names = [n for n in _git("ls-files", "-z").decode().split("\0") if n]
    return {n: (ROOT / n).read_bytes() if (ROOT / n).is_file() else None for n in names}


def main(argv: list[str]) -> int:
    rules = load_rules()
    files = tracked_files() if "--all" in argv else staged_files()
    problems = check_files(files, rules)
    if problems:
        print("pre-commit check FAILED:")
        for path, reason in problems:
            print(f"  {path}: {reason}")
        return 1
    print(f"pre-commit check passed ({len(files)} file(s) checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
