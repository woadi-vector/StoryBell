"""Child-goodbye recognition (task 2.11; R16.2).

Runs on redacted text, after Lane 1 has allowed it. It is deliberately narrow: a wrong match ends the child's call,
while a missed goodbye only means Santa answers and the child can still use the hang-up control. So the Turn must
END with a goodbye phrase ("okay, bye Santa!", "I have to go now"), not merely contain one, and questions,
negations, and reported speech never count ("do I have to go?", "I don't want to say goodbye",
"my mom said goodbye").
"""
from __future__ import annotations

import re

_PHRASES = tuple(tuple(p.split()) for p in (
    "bye", "bye bye", "goodbye", "good bye", "bye for now", "see you", "see you later", "see you soon", "see ya",
    "good night", "goodnight", "night night", "gotta go", "got to go", "i have to go", "i need to go",
    "i've got to go", "i'm going now", "talk to you later",
))
# Words that may trail a goodbye without changing it ("bye Santa", "I have to go now", "bye, love you").
_TRAIL = {"santa", "claus", "father", "christmas", "merry", "mr", "now", "then", "okay", "ok", "love", "you",
          "thank", "thanks", "again", "everyone", "and"}
_NEGATIONS = {"don't", "dont", "do", "not", "never", "no", "won't", "can't", "didn't", "doesn't"}
_QUESTION_STARTS = {"do", "does", "did", "can", "could", "should", "why", "when", "what", "if", "how", "where",
                    "will", "would", "is", "are"}
_REPORTED = {"say", "said", "says", "saying", "to"}
_CLAUSES = re.compile(r"[.!;,]+")
_WORD = re.compile(r"[a-z']+")


def _clause_words(clause: str) -> list[str]:
    return [w.strip("'") for w in _WORD.findall(clause) if w.strip("'")]


def _ends_with_phrase(words: list[str]) -> tuple[str, ...] | None:
    for p in sorted(_PHRASES, key=len, reverse=True):
        if len(words) >= len(p) and tuple(words[-len(p):]) == p:
            return p
    return None


def is_goodbye(text: str) -> bool:
    t = (text or "").replace("\u2019", "'").replace("\u2018", "'").lower().strip()
    if not t or t.endswith("?"):
        return False
    for clause in reversed(_CLAUSES.split(t)):
        words = _clause_words(clause)
        while words:
            p = _ends_with_phrase(words)
            if p is not None:
                head = words[:-len(p)]
                if head and (head[0] in _QUESTION_STARTS or head[-1] in _REPORTED):
                    return False
                return not (set(head) & _NEGATIONS)
            if words[-1] not in _TRAIL:
                return False
            words.pop()
        # The clause held only trailing words ("Santa", "love you"): judge the clause before it.
    return False
