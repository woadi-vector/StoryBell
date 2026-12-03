"""Identifier redaction on the final Turn text (task 2.5; R5.1 to R5.3, R5.6).

Adapted from the author's earlier public project, deadline/worker/detector.py: phone digit runs
(numerals, number words, and joined groups), emails in spoken, joined, and mixed forms, and
self-introductions with the "I'm five" guards (`NOT_A_NAME`, `_is_numberish`). New here: surnames,
street addresses, and school names, and an allowlist of first names the parent supplied.

Input is the joined final transcript of one Turn, as Twilio's speech recognition produced it, with
smart formatting on (numerals, capitals, punctuation) or off. Output is the same text with each
identifier replaced by a typed placeholder, for example "[street]".

Scope, stated honestly: this catches direct, spoken identifiers in common phrasings. It does not
catch contextual clues ("the blue house next to the fire station"), deliberate evasion, spelling
games, or identifiers split across Turns, and it does not guarantee that nothing gets through.
Twilio's speech recognition hears the audio before any of this runs (R12.7).

Children's speech is full of "I'm" + a feeling ("I'm sad", "I'm scared"), and Lane 2 must see those
words. So "I'm" and "I am" count as an introduction only when the next word is capitalized, not a
common word, and not a number. The strong patterns ("my name is", "call me") need no capital.

The original values are kept in memory on the result for the echo check (Lane 3, task 2.8) for the
current Turn only. They are never logged, never returned to a client, and excluded from `repr`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

PLACEHOLDERS = {
    "phone": "[phone]",
    "email": "[email]",
    "intro": "[name]",
    "surname": "[name]",
    "street_address": "[street]",
    "school": "[school]",
}
SPAN_KINDS = frozenset(PLACEHOLDERS)

# ---------------------------------------------------------------- word lists (from deadline, extended)
NUMBER_WORDS = {"zero", "oh", "o", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "niner"}
OTHER_NUMBER_WORDS = {
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred",
    "half", "almost", "nearly",
}
# Words that follow "I'm" / "call me" / a first name but are not names. A heuristic, not complete.
NOT_A_NAME = {
    "a", "an", "the", "not", "so", "really", "just", "from", "in", "at", "on", "here", "there", "going",
    "gonna", "good", "fine", "ok", "okay", "sure", "sorry", "glad", "happy", "tired", "back", "home", "free",
    "busy", "new", "also", "still", "very", "pretty", "kind", "sort", "doing", "well", "great", "alright",
    "all", "about", "looking", "calling", "trying", "excited", "nervous", "into", "with", "like", "only",
    "always", "never", "usually", "actually", "later", "tomorrow", "tonight", "and", "but", "or", "because",
    "to", "too", "my", "your", "his", "her", "our", "their", "is", "was", "are", "be", "been", "it", "that",
    "this", "what", "who", "when", "where", "why", "how", "if", "then", "than", "of", "for", "by", "up",
    "down", "out", "over", "off", "now", "today", "yesterday", "santa", "santa's", "mrs", "claus", "elf",
    "elves", "reindeer", "rudolph", "christmas", "please", "thank", "thanks", "yes", "no", "maybe",
    # feelings and states children say after "I'm" (Lane 2 must see these)
    "sad", "mad", "angry", "scared", "afraid", "worried", "lonely", "sick", "hurt", "cold", "hot", "hungry",
    "thirsty", "sleepy", "bored", "grumpy", "upset", "crying", "shy", "brave", "big", "little", "small",
    "tall", "short", "fast", "strong", "silly", "funny", "nice", "naughty", "bad", "fun", "ready", "done",
    "finished", "older", "younger", "older", "five", "six", "seven", "eight", "nine", "ten", "turning",
    "almost", "nearly", "being", "having", "playing", "making", "building", "drawing", "eating", "wearing",
    "dressed", "allowed", "supposed", "learning", "growing", "years", "year", "old", "best", "first",
    "last", "only", "one", "the", "your", "santas", "helper", "friend", "princess", "dinosaur", "superhero",
    "monster", "dragon", "unicorn", "pirate", "robot", "puppy", "kitty", "bear", "snowman",
}
# Strong introductions: what follows is a name even in lowercase.
STRONG_INTROS = [
    ["my", "name", "is"], ["my", "name's"], ["my", "names"], ["call", "me"], ["my", "full", "name", "is"],
    ["my", "last", "name", "is"], ["my", "surname", "is"], ["my", "real", "name", "is"],
]
# Weak introductions: only with a capitalized, non-common next word ("I'm Pip", never "I'm sad").
WEAK_INTROS = [["i'm"], ["im"], ["i", "am"], ["this", "is"]]
SURNAME_INTROS = (["my", "last", "name", "is"], ["my", "surname", "is"])
_INTRO_STOP = {"and", "but", "i", "you", "from", "at", "dot", "is", "im", "i'm", "my", "so", "because", "or"}

STREET_SUFFIXES = {
    "street", "st", "lane", "ln", "road", "rd", "avenue", "ave", "drive", "dr", "court", "ct", "way",
    "boulevard", "blvd", "place", "pl", "circle", "terrace", "trail", "parkway", "highway", "hwy", "crescent",
    "close", "row", "square",
}
# Words that, right before a suffix, mean it is not an address ("the road", "my street", "candy lane"?)
NOT_A_STREET_NAME = {
    "the", "a", "an", "my", "our", "your", "his", "her", "their", "this", "that", "same", "next", "busy",
    "big", "long", "dirt", "main", "milky", "one", "other", "whole", "on", "in", "at", "to", "down", "up",
    "across", "of", "and", "slow", "fast", "memory", "bowling", "bike", "every", "which", "what",
}
SCHOOL_WORDS = {"elementary", "school", "academy", "preschool", "pre-school", "kindergarten", "primary",
                "montessori", "daycare", "nursery"}
# Words before a school word that make it generic ("my school", "Sunday school", "the big school").
NOT_A_SCHOOL_NAME = NOT_A_STREET_NAME | {
    "sunday", "high", "middle", "elementary", "preschool", "pre-school", "new", "old", "art", "dance", "swim",
    "music", "ballet", "karate", "ski", "summer", "night", "grade", "go", "went", "going", "after", "before",
    "from", "for", "kindergarten", "primary", "nursery", "daycare", "big", "little", "magic", "wizard",
    "santa's", "santas", "elf", "reindeer", "flying", "school", "at", "with", "like", "love", "hate",
}
TLDS = {"com", "org", "net", "io", "edu", "gov", "co", "us", "me", "uk"}
_LOCAL_SEPARATORS = {"dot", "period", "underscore", "dash", "hyphen"}
_NOT_LOCAL_PART = {"is", "email", "e-mail", "address", "my", "me", "at", "to", "it's", "its", "and", "live",
                   "lives", "home", "school", "look", "looked", "play", "played", "are", "was", "were"}
_JOINED_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")
_SEPARATED_DIGITS = re.compile(r"^[\d\-.()]+$")
_HOUSE_NUMBER = re.compile(r"^\d{1,6}[a-z]?$")
_PUNCT = ".,;:!?()\"'\u201c\u201d\u2018\u2019-"  # no brackets: "[street]" stays a placeholder
_PLACEHOLDER_TOKEN = re.compile(r"^\[(phone|email|name|street|school)\][.,;:!?]*$")


def _norm(tok: str) -> str:
    return tok.lower().strip(_PUNCT).replace("\u2019", "'")


def _digit_count(norm: str) -> int:
    if norm in NUMBER_WORDS:
        return 1
    if norm.isdigit():
        return len(norm)
    if norm and _SEPARATED_DIGITS.match(norm) and any(c.isdigit() for c in norm):
        return sum(c.isdigit() for c in norm)
    return 0


def _is_numberish(norm: str) -> bool:
    return norm in NUMBER_WORDS or norm in OTHER_NUMBER_WORDS or any(c.isdigit() for c in norm)


def _is_capitalized(tok: str) -> bool:
    """Starts with a capital, and is not "I" or "A" (which are capitalized for other reasons)."""
    core = tok.strip(_PUNCT)
    return bool(core) and core[0].isupper() and core not in ("I", "A", "I'm", "I've", "I'll", "I'd")


@dataclass(frozen=True)
class Span:
    start: int   # token index, inclusive
    end: int     # token index, exclusive
    kind: str


@dataclass
class RedactionResult:
    text: str
    spans: tuple[Span, ...]
    _originals: tuple[str, ...] = field(default=(), repr=False)

    @property
    def span_counts(self) -> dict[str, int]:
        """Counts by kind, for the content-free log (`span_counts`)."""
        out: dict[str, int] = {}
        for s in self.spans:
            out[s.kind] = out.get(s.kind, 0) + 1
        return out

    @property
    def originals(self) -> tuple[str, ...]:
        """The redacted values, for the echo check in this Turn only. Never log or send these."""
        return self._originals

    def __repr__(self) -> str:  # never show content, even in a traceback
        return f"RedactionResult(spans={self.span_counts})"


class Redactor:
    def __init__(self, first_names: list[str] | tuple[str, ...] = ()):
        self.first_names = frozenset(n.strip().lower() for n in first_names if isinstance(n, str) and n.strip())

    # ---- public ----
    def redact(self, text: str) -> RedactionResult:
        if not isinstance(text, str) or not text.strip():
            return RedactionResult(text="" if not isinstance(text, str) else text, spans=())
        toks = text.split()
        low = [_norm(t) for t in toks]
        spans: list[Span] = []
        spans += self._phones(low)
        spans += self._emails(low)
        spans += self._streets(toks, low)
        spans += self._schools(toks, low)
        spans += self._intros(toks, low)
        spans += self._surnames(toks, low, spans)
        merged = _merge(spans, len(toks))
        out: list[str] = []
        originals: list[str] = []
        i = 0
        for s in merged:
            out.extend(toks[i:s.start])
            trail = toks[s.end - 1][len(toks[s.end - 1].rstrip(".,;:!?")):]
            out.append(PLACEHOLDERS[s.kind] + trail)
            originals.append(" ".join(t.strip(_PUNCT) for t in toks[s.start:s.end]))
            i = s.end
        out.extend(toks[i:])
        return RedactionResult(text=" ".join(out), spans=tuple(merged), _originals=tuple(originals))

    # ---- detectors ----
    def _phones(self, low: list[str]) -> list[Span]:
        """Runs of digits (numerals, number words, "555-0142") totalling 7 or more digits."""
        spans, i = [], 0
        while i < len(low):
            if _digit_count(low[i]) > 0:
                j, total = i, 0
                while j < len(low) and _digit_count(low[j]) > 0:
                    total += _digit_count(low[j])
                    j += 1
                if total >= 7:
                    spans.append(Span(i, j, "phone"))
                i = j
            else:
                i += 1
        return spans

    def _emails(self, low: list[str]) -> list[Span]:
        spans: list[Span] = []
        for k, tok in enumerate(low):
            if "@" in tok and tok != "@":
                start = _local_start(low, k) if tok.startswith("@") and k > 0 and low[k - 1] not in _NOT_LOCAL_PART else k
                spans.append(Span(start, k + 1, "email"))
                continue
            if tok not in ("at", "@") or k == 0 or low[k - 1] in _NOT_LOCAL_PART:
                continue
            end = _domain_end(low, k + 1)
            if end is not None:
                spans.append(Span(_local_start(low, k), end + 1, "email"))
        return spans

    def _streets(self, toks: list[str], low: list[str]) -> list[Span]:
        """"12 Snowberry Lane", "Snowberry Lane", "12 Elm St." One to three name words, then a suffix.
        Without a house number, a name word must be capitalized or follow "on"/"at"/"live(s) on"."""
        spans: list[Span] = []
        for k, w in enumerate(low):
            if w not in STREET_SUFFIXES or k == 0:
                continue
            j = k - 1
            names = 0
            while j >= 0 and names < 3 and low[j] not in NOT_A_STREET_NAME and not _is_numberish(low[j]) \
                    and low[j] not in STREET_SUFFIXES and low[j] and not _PLACEHOLDER_TOKEN.match(low[j]):
                j -= 1
                names += 1
            if names == 0:
                continue
            start = j + 1
            has_number = j >= 0 and bool(_HOUSE_NUMBER.match(low[j]))
            if has_number:
                start = j
            capital = any(_is_capitalized(toks[x]) for x in range(j + 1, k))
            located = j >= 0 and low[j] in ("on", "at") or has_number
            if w in ("st", "dr", "ct", "pl", "ln", "rd") and not (has_number or capital):
                continue  # "dr" alone is too ambiguous without a number or a capital
            if has_number or capital or located:
                spans.append(Span(start, k + 1, "street_address"))
        return spans

    def _schools(self, toks: list[str], low: list[str]) -> list[Span]:
        """"Hollyridge Elementary", "Maple Grove School", "Hollyridge Elementary School"."""
        spans: list[Span] = []
        k = 0
        while k < len(low):
            if low[k] not in SCHOOL_WORDS:
                k += 1
                continue
            end = k + 1
            while end < len(low) and low[end] in SCHOOL_WORDS:
                end += 1
            j = k - 1
            names = 0
            while j >= 0 and names < 3 and low[j] not in NOT_A_SCHOOL_NAME and not _is_numberish(low[j]) \
                    and low[j] and not _PLACEHOLDER_TOKEN.match(low[j]):
                j -= 1
                names += 1
            if names > 0:
                capital = any(_is_capitalized(toks[x]) for x in range(j + 1, k))
                after_go = j >= 0 and low[j] in ("to", "at")
                if capital or after_go:
                    spans.append(Span(j + 1, end, "school"))
            k = end
        return spans

    def _intros(self, toks: list[str], low: list[str]) -> list[Span]:
        spans: list[Span] = []
        n = len(low)
        for i in range(n):
            for pat, strong in [(p, True) for p in STRONG_INTROS] + [(p, False) for p in WEAK_INTROS]:
                if low[i:i + len(pat)] != pat:
                    continue
                start = i + len(pat)
                if start >= n:
                    break
                nxt = low[start]
                if _is_numberish(nxt) or nxt in NOT_A_NAME or _PLACEHOLDER_TOKEN.match(nxt):
                    break  # "I'm five", "I'm sad", "my name is a secret"
                if not strong and not _is_capitalized(toks[start]):
                    break  # weak pattern: "i'm pip" (lowercase) is not trusted as a name
                end, cnt = start, 0
                while end < n and cnt < 2 and low[end] not in _INTRO_STOP and low[end] not in NOT_A_NAME \
                        and not _is_numberish(low[end]):
                    end += 1
                    cnt += 1
                surname_pattern = pat in SURNAME_INTROS
                # Keep allowed first names (R5.2); redact everything else in the name.
                x = start
                while x < end:
                    if low[x] in self.first_names and not surname_pattern:
                        x += 1
                        continue
                    y = x
                    while y < end and not (low[y] in self.first_names and not surname_pattern):
                        y += 1
                    y = max(y, x + 1)  # always make progress
                    spans.append(Span(x, y, "surname" if (x > start or surname_pattern) else "intro"))
                    x = y
                break
        return spans

    def _surnames(self, toks: list[str], low: list[str], found: list[Span]) -> list[Span]:
        """A capitalized, non-common word right after an allowed first name: "Pip Quillfeather"."""
        covered = {x for s in found for x in range(s.start, s.end)}
        spans: list[Span] = []
        for k in range(len(low) - 1):
            if low[k] in self.first_names and k + 1 not in covered:
                nxt = low[k + 1]
                if _is_capitalized(toks[k + 1]) and nxt not in NOT_A_NAME and nxt not in self.first_names \
                        and not _is_numberish(nxt) and nxt not in _INTRO_STOP:
                    spans.append(Span(k + 1, k + 2, "surname"))
        return spans


# ---------------------------------------------------------------- helpers

def _domain_end(low: list[str], i: int) -> int | None:
    if i >= len(low):
        return None
    if _JOINED_DOMAIN.match(low[i]) and low[i].rsplit(".", 1)[1] in TLDS:
        return i
    j, labels = i, 0
    while j < len(low) and labels < 4 and low[j] and low[j].replace("-", "").isalnum() and low[j] not in ("dot", "at"):
        if j + 2 < len(low) and low[j + 1] == "dot":
            nxt = low[j + 2]
            if nxt in TLDS or (_JOINED_DOMAIN.match(nxt) and nxt.rsplit(".", 1)[1] in TLDS):
                return j + 2
            j, labels = j + 2, labels + 1
            continue
        return None
    return None


def _local_start(low: list[str], k: int) -> int:
    j = k - 1
    while True:
        if (len(low[j]) == 1 and low[j].isalpha()) or low[j].isdigit() or low[j] in NUMBER_WORDS:
            while j - 1 >= 0 and ((len(low[j - 1]) == 1 and low[j - 1].isalpha()) or low[j - 1].isdigit()
                                  or low[j - 1] in NUMBER_WORDS):
                j -= 1
            if all(x.isdigit() or x in NUMBER_WORDS for x in low[j:k]) and j - 1 >= 0 and low[j - 1] not in _NOT_LOCAL_PART:
                j -= 1
        if j - 2 >= 0 and low[j - 1] in _LOCAL_SEPARATORS and low[j - 2] not in _NOT_LOCAL_PART:
            j -= 2
            continue
        return j


_PRIORITY = {"email": 0, "phone": 1, "street_address": 2, "school": 3, "surname": 4, "intro": 5}


def _merge(spans: list[Span], n: int) -> list[Span]:
    """Union overlapping spans. The merged span keeps the highest-priority kind."""
    if not spans:
        return []
    spans = sorted(spans, key=lambda s: (s.start, -s.end))
    out: list[Span] = []
    for s in spans:
        if out and s.start < out[-1].end:
            last = out[-1]
            kind = min((last.kind, s.kind), key=_PRIORITY.__getitem__)
            out[-1] = Span(last.start, max(last.end, s.end), kind)
        else:
            out.append(s)
    return [Span(max(0, s.start), min(n, s.end), s.kind) for s in out]


def redact(text: str, first_names: list[str] | tuple[str, ...] = ()) -> RedactionResult:
    return Redactor(first_names).redact(text)
