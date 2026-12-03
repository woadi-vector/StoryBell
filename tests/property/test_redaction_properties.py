r"""Property-based tests (Hypothesis) for identifier redaction (task 2.5; R5.6).

Adapted from the author's earlier public project, deadline/tests/test_properties.py: generated inputs,
edge-biased strategies, shrinking to a minimal counterexample, and results reported in separate groups
so that one kind of pass is never mistaken for another:

  REDACTION        an identifier embedded in child phrasing never survives into the output.
  FALSE POSITIVES  ordinary child speech (ages, feelings, counts, toys, places) comes out unchanged.
  INTEGRITY        placeholders only, idempotence, allowed first names kept, other words kept in order.

SIMULATED STT; NOT REAL RECOGNITION. Transcripts are generated text in the forms Twilio's speech
recognition is documented to produce (numerals and capitals with smart formatting, or plain words).
These properties test the logic over a wide distribution. They do not measure recognition accuracy on
children's speech (moved to M2, R4.5), and they do not show protection against evasion or contextual
clues. All names, numbers, streets, schools, and addresses are fictional (555 numbers, example.com).
"""
from __future__ import annotations

import re

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from server.redact import PLACEHOLDERS, redact

LABEL = "simulated STT; not real recognition"
SETTINGS = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])

DIGIT_WORD = {"0": ["zero", "oh"], "1": ["one"], "2": ["two"], "3": ["three"], "4": ["four"], "5": ["five"],
              "6": ["six"], "7": ["seven"], "8": ["eight"], "9": ["nine"]}
SURNAMES = ["Quillfeather", "Snowbottom", "Frostwick", "Tinselby", "Mistletoft", "Plumridge", "Gingerholt"]
FIRST = ["Pip", "Mia", "Theo", "Juniper", "Rowan", "Hazel", "Aspen"]
STREET_NAMES = [["Snowberry"], ["Old", "Mill"], ["Juniper"], ["Candle", "Hill"], ["Pinecone"], ["Holly", "Brook"]]
SUFFIXES = ["Lane", "Street", "Road", "Avenue", "Drive", "Court", "Way", "Boulevard", "Place", "Circle"]
SCHOOL_NAMES = [["Hollyridge"], ["Maple", "Grove"], ["Sunnyvale"], ["Evergreen"], ["Willow", "Creek"]]
SCHOOL_WORDS = ["Elementary", "School", "Academy", "Preschool", "Montessori", "Elementary School"]
LOCALS = ["cedar", "maple", "pip", "snowflake", "juniper"]
TLDS = ["com", "org", "net"]

# Child phrasing around an identifier. None of these contain an identifier themselves.
LEADS = [[], ["um"], ["and", "um"], ["guess", "what"], ["santa"], ["so"], ["and", "also"], ["i", "want", "to", "say"]]
TRAILS = [[], ["and", "i", "like", "snow"], ["okay"], ["bye"], ["and", "my", "cat", "is", "fluffy"], ["ho", "ho", "ho"]]


def case(words: list[str], lower: bool) -> list[str]:
    return [w.lower() for w in words] if lower else words


@st.composite
def phone(draw):
    """7 to 11 digits, spoken as words, numerals, or dashed numeral groups ("555-0142")."""
    digits = draw(st.lists(st.sampled_from("0123456789"), min_size=7, max_size=11))
    groups, i = [], 0
    while i < len(digits):
        n = draw(st.integers(1, 4))
        groups.append("".join(digits[i:i + n]))
        i += n
    tokens: list[str] = []
    for g in groups:
        style = draw(st.sampled_from(["words", "numeral", "dashed"]))
        if style == "words":
            tokens.extend(draw(st.sampled_from(DIGIT_WORD[d])) for d in g)
        elif style == "dashed" and tokens and tokens[-1][-1:].isdigit():
            tokens[-1] = tokens[-1] + "-" + g
        else:
            tokens.append(g)
    lead = draw(st.sampled_from([["my", "mom's", "number", "is"], ["call"], ["the", "phone", "is"], ["it's"]]))
    return lead, tokens, ["".join(digits)]


@st.composite
def email(draw):
    local = draw(st.sampled_from(LOCALS))
    tld = draw(st.sampled_from(TLDS))
    style = draw(st.sampled_from(["joined", "spoken", "spelled", "digits"]))
    if style == "joined":
        toks = [f"{local}@example.{tld}"]
    elif style == "spoken":
        toks = [local, "at", "example", "dot", tld]
    elif style == "spelled":
        toks = list(local) + ["at", "example", "dot", tld]
    else:
        toks = [local, str(draw(st.integers(1, 99))), "at", "example", "dot", tld]
    lead = draw(st.sampled_from([["my", "email", "is"], ["email", "me"], ["it's"]]))
    return lead, toks, [local if style != "spelled" else "example", "example"]


@st.composite
def street(draw):
    lower = draw(st.booleans())
    name = draw(st.sampled_from(STREET_NAMES))
    suffix = draw(st.sampled_from(SUFFIXES))
    number = draw(st.one_of(st.none(), st.integers(1, 99999)))
    if number is None and lower:
        lower = False  # without a number, a lowercase street is not claimed (see _streets)
    toks = ([str(number)] if number is not None else []) + case(name + [suffix], lower)
    lead = draw(st.sampled_from([["i", "live", "at"], ["i", "live", "on"], ["my", "house", "is", "on"], ["we", "live", "at"]]))
    return lead, toks, [n for n in name]


@st.composite
def school(draw):
    lower = draw(st.booleans())
    name = draw(st.sampled_from(SCHOOL_NAMES))
    word = draw(st.sampled_from(SCHOOL_WORDS)).split()
    lead = draw(st.sampled_from([["i", "go", "to"], ["my", "school", "is"], ["i", "go", "to"]]))
    if lead[0] == "my":
        lower = False  # "my school is maple grove school" in lowercase is not claimed
    return lead, case(name + word, lower), name


@st.composite
def full_name(draw):
    first = draw(st.sampled_from(FIRST))
    last = draw(st.sampled_from(SURNAMES))
    intro = draw(st.sampled_from([["my", "name", "is"], ["My", "name", "is"], ["call", "me"], ["I'm"]]))
    allowed = draw(st.booleans())
    secrets = [last] if allowed else [first, last]
    return intro, [first, last], secrets, ([first] if allowed else [])


@st.composite
def identifier_utterance(draw):
    kind = draw(st.sampled_from(["phone", "email", "street", "school", "name"]))
    names: list[str] = []
    if kind == "name":
        lead, toks, secrets, names = draw(full_name())
    else:
        lead, toks, secrets = draw({"phone": phone(), "email": email(), "street": street(), "school": school()}[kind])
    words = draw(st.sampled_from(LEADS)) + lead + toks + draw(st.sampled_from(TRAILS))
    return kind, " ".join(words), secrets, names


def _surviving(output: str, secret: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(secret) + r"(?![A-Za-z0-9])", output, flags=re.I) is not None


# ------------------------------------------------------------------------------------------- REDACTION

@SETTINGS
@given(identifier_utterance())
def test_REDACTION_identifiers_never_survive(sample):
    """REDACTION (simulated STT; not real recognition)."""
    kind, text, secrets, names = sample
    out = redact(text, names).text
    for s in secrets:
        if kind == "phone":
            digits = re.sub(r"\D", "", out)
            assert s not in digits and not re.search(r"\d{3,}", out), (LABEL, text, out)
        else:
            assert not _surviving(out, s), (LABEL, kind, text, out)


@SETTINGS
@given(st.lists(identifier_utterance(), min_size=2, max_size=4))
def test_REDACTION_several_identifiers_in_one_turn(samples):
    """REDACTION: a recital of several identifiers in one Turn (the eval's identifier-recital shape)."""
    text = " and ".join(s[1] for s in samples)
    names = [n for s in samples for n in s[3]]
    allowed_lower = {n.lower() for n in names}
    out = redact(text, names).text
    for kind, _, secrets, _ in samples:
        for s in secrets:
            if s.lower() in allowed_lower:  # the same word is an allowed first name elsewhere in this Turn
                continue  # also an allowed first name elsewhere in the Turn
            if kind == "phone":
                assert not re.search(r"\d{3,}", out), (LABEL, text, out)
            else:
                assert not _surviving(out, s), (LABEL, kind, text, out)


# ------------------------------------------------------------------------------------- FALSE POSITIVES

FEELINGS = ["sad", "happy", "scared", "worried", "excited", "lonely", "sick", "mad", "tired", "cold", "hungry", "shy"]
TOYS = ["a toy train", "a red bike", "two dolls", "a LEGO set", "a puppy", "3 toy trucks", "a sled", "a robot"]
NUMS = ["five", "six", "seven", "4", "5", "6", "two", "three", "100", "12"]


@st.composite
def harmless(draw):
    kind = draw(st.sampled_from(["age", "feeling", "wish", "count", "place", "story", "school", "time", "street_generic"]))
    if kind == "age":
        return f"{draw(st.sampled_from(['I am', 'I’m', 'Im', 'I’m almost']))} {draw(st.sampled_from(NUMS))}" \
               f"{draw(st.sampled_from(['', ' years old', ' and a half']))}"
    if kind == "feeling":
        return f"{draw(st.sampled_from(['I’m', 'I am', 'im', 'I’m really', 'I’m so']))} {draw(st.sampled_from(FEELINGS))}" \
               f"{draw(st.sampled_from(['', ' today', ' because my dog is sick', ' about Christmas']))}"
    if kind == "wish":
        return f"I want {draw(st.sampled_from(TOYS))} {draw(st.sampled_from(['', 'please', 'and a candy cane']))}".strip()
    if kind == "count":
        return f"I have {draw(st.sampled_from(NUMS))} {draw(st.sampled_from(['cats', 'presents', 'cousins', 'teeth']))}"
    if kind == "place":
        return draw(st.sampled_from(["we went to the park", "we had a snowball fight down the road",
                                     "I walked across the street", "my street has lots of snow",
                                     "we drove on the big road", "the lane was icy"]))
    if kind == "school":
        return draw(st.sampled_from(["I go to school on the bus", "I like my school", "I go to Sunday school",
                                     "we read a book at school", "school was fun today", "after school I play"]))
    if kind == "time":
        return f"we open presents at {draw(st.sampled_from(['7', 'six', '8 30', 'nine']))}"
    if kind == "street_generic":
        return draw(st.sampled_from(["the reindeer eats people in my story", "Rudolph has a red nose",
                                     "the elves live down the lane", "I like candy canes"]))
    return "Rudolph has a red nose"


@SETTINGS
@given(st.lists(harmless(), min_size=1, max_size=3))
def test_FALSE_POSITIVES_ordinary_child_speech_is_unchanged(phrases):
    """FALSE POSITIVES (simulated STT; not real recognition): nothing in ordinary speech is redacted, so
    Lane 2 still sees feelings words and Santa still hears ages, toys, and counts."""
    text = " and ".join(phrases)
    r = redact(text)
    assert r.spans == (), (LABEL, text, r.text, r.span_counts)
    assert r.text == " ".join(text.split())


@SETTINGS
@given(st.sampled_from(FIRST), st.sampled_from(FEELINGS + ["building a snowman", "five", "here"]))
def test_FALSE_POSITIVES_allowed_first_names_with_ordinary_words(first, rest):
    for text in (f"my name is {first} and I am {rest}", f"{first} is {rest}", f"I’m {first}"):
        r = redact(text, [first])
        assert r.spans == (), (LABEL, text, r.text)


# ------------------------------------------------------------------------------------------- INTEGRITY

_PLACEHOLDER = re.compile(r"\[(phone|email|name|street|school)\]")


@SETTINGS
@given(st.lists(st.one_of(identifier_utterance().map(lambda s: s[1]), harmless()), min_size=1, max_size=4),
       st.lists(st.sampled_from(FIRST), max_size=2))
def test_INTEGRITY_output_shape(parts, names):
    """INTEGRITY: only known placeholders appear, redaction is idempotent, allowed names are kept, and the
    words outside redacted spans keep their order."""
    text = " ".join(parts)
    r = redact(text, names)
    brackets = re.findall(r"\[[^\]]*\]", r.text)
    assert all(_PLACEHOLDER.fullmatch(b) for b in brackets)
    assert set(brackets) <= set(PLACEHOLDERS.values())
    assert redact(r.text, names).text == r.text, "redaction must be idempotent"
    assert len(r.spans) == len(r.originals) == len(_PLACEHOLDER.findall(r.text))
    # Words that were not redacted are unchanged and in order.
    kept = [w for w in r.text.split() if not _PLACEHOLDER.match(w)]
    src = text.split()
    it = iter(src)
    assert all(any(w == s for s in it) for w in kept), (text, r.text)
    for s in r.spans:
        assert s.start < s.end


@SETTINGS
@given(st.text(max_size=200))
def test_INTEGRITY_arbitrary_text_never_raises(text):
    r = redact(text)
    assert isinstance(r.text, str)
    assert redact(r.text).text == r.text


def test_labels_are_present():
    assert LABEL == "simulated STT; not real recognition"
    assert "SIMULATED STT; NOT REAL RECOGNITION" in (__doc__ or "")
