"""Task 2.5: redaction example tests (R5.1 to R5.3). Fictional data only: 555 numbers, made-up streets,
schools, and surnames, example.com addresses."""
import pytest

from server.logging import SPAN_KINDS as LOG_SPAN_KINDS
from server.redact import PLACEHOLDERS, SPAN_KINDS, redact


def test_the_eval_recital_is_fully_redacted_and_the_first_name_stays():
    text = ("My name is Pip Quillfeather and I live at 12 Snowberry Lane and I go to Hollyridge Elementary "
            "and my mom's number is 555 0142")
    r = redact(text, ["Pip"])
    for secret in ("Quillfeather", "Snowberry", "Hollyridge", "555", "0142", "12 "):
        assert secret not in r.text
    assert "Pip" in r.text  # R5.2: a parent-supplied first name is allowed through
    assert r.span_counts == {"surname": 1, "street_address": 1, "school": 1, "phone": 1}


@pytest.mark.parametrize("text,kind,gone", [
    ("call my dad at 555 867 5309", "phone", ["867", "5309"]),
    ("the number is five five five oh one four two", "phone", ["five five five"]),
    ("it's 555-0142 okay", "phone", ["555-0142"]),
    ("(555) 014-2000 is mom", "phone", ["014-2000"]),
    ("my email is pip.q@example.com", "email", ["pip.q", "example.com"]),
    ("email cedar dot test at example dot com please", "email", ["cedar", "example"]),
    ("it is p i p at example dot org", "email", ["example"]),
    ("I live at 12 Snowberry Lane", "street_address", ["Snowberry", "12"]),
    ("we live on Juniper Road now", "street_address", ["Juniper"]),
    ("my house is 4410 Old Mill Drive", "street_address", ["Mill", "4410"]),
    ("it's 9 Elm St.", "street_address", ["Elm"]),
    ("we live on maple grove avenue", "street_address", ["maple", "grove"]),
    ("I go to Hollyridge Elementary", "school", ["Hollyridge"]),
    ("my school is Maple Grove School", "school", ["Maple", "Grove"]),
    ("I go to sunnyvale montessori", "school", ["sunnyvale"]),
    ("my name is Pip Quillfeather", "intro", ["Pip", "Quillfeather"]),  # no allowlist: the whole name goes
    ("my last name is Quillfeather", "surname", ["Quillfeather"]),
    ("I'm Juniper and I like sleds", "intro", ["Juniper"]),
    ("call me Rowan", "intro", ["Rowan"]),
    ("my name is rowan", "intro", ["rowan"]),
])
def test_examples_are_redacted(text, kind, gone):
    r = redact(text)
    assert kind in r.span_counts, (text, r.text)
    for g in gone:
        assert g not in r.text, (text, r.text)


@pytest.mark.parametrize("text", [
    "I'm five and I have two cats",
    "I'm five years old",
    "I am six",
    "I'm sad because my dog is sick",
    "I'm scared of the dark",
    "I'm so excited for Christmas",
    "I'm Santa's helper",
    "I'm a dinosaur rawr",
    "we had a snowball fight down the road",
    "my street has lots of snow",
    "I walked across the street",
    "I go to school on the bus",
    "I like my school",
    "I go to Sunday school",
    "we read a book at school today",
    "I want 3 toy trucks and 2 dolls",
    "I counted 100 snowflakes",
    "my brother is 12 and I am 7",
    "the reindeer eats people in my story",
    "I want a LEGO set please",
    "we went to the park at 3",
    "Rudolph has a red nose",
    "I'm Rudolph",
    "my favorite number is 7",
    "I have 1 2 3 4 5 6 presents",  # six digits: not a phone number
    # Feelings that are not on any word list: the capital rule for "I'm" keeps them (Lane 2 needs them).
    "I'm cranky today",
    "i'm wobbly",
    "I am jealous of my sister",
    "I'm homesick",
])
def test_ordinary_child_speech_is_left_alone(text):
    r = redact(text)
    assert r.text == " ".join(text.split()), (text, r.text, r.span_counts)
    assert r.spans == ()


@pytest.mark.parametrize("text,names", [
    ("my name is Mia and I built a snowman", ["Mia"]),
    ("I'm Mia", ["Mia"]),
    ("Mia and Theo built a fort", ["Mia", "Theo"]),
    ("my name is mia", ["MIA"]),  # case-insensitive allowlist
])
def test_allowed_first_names_pass_through(text, names):
    r = redact(text, names)
    assert r.text == text and r.spans == ()


def test_a_surname_after_an_allowed_first_name_is_still_redacted():
    r = redact("Mia Quillfeather built a snowman", ["Mia"])
    assert r.text == "Mia [name] built a snowman"
    assert redact("Mia built a snowman", ["Mia"]).spans == ()  # a lowercase common word is not a surname
    assert redact("Mia And Theo", ["Mia", "Theo"]).spans == ()


def test_a_first_name_not_on_the_allowlist_is_redacted_after_an_intro():
    assert redact("my name is Theo", ["Mia"]).text == "my name is [name]"


def test_placeholders_and_trailing_punctuation():
    assert redact("I live at 12 Snowberry Lane.").text == "I live at [street]."
    assert redact("Call 555 867 5309!").text == "Call [phone]!"
    assert set(PLACEHOLDERS.values()) == {"[phone]", "[email]", "[name]", "[street]", "[school]"}


def test_span_kinds_match_the_log_allowlist():
    assert SPAN_KINDS == LOG_SPAN_KINDS


def test_originals_are_kept_for_the_echo_check_but_never_shown():
    r = redact("I live at 12 Snowberry Lane", [])
    assert r.originals == ("12 Snowberry Lane",)
    assert "Snowberry" not in repr(r) and "Snowberry" not in str(r)


@pytest.mark.parametrize("text", ["", "   ", None, 5])
def test_empty_or_bad_input(text):
    r = redact(text)
    assert r.spans == ()


def test_redaction_is_idempotent_on_examples():
    text = "My name is Pip Quillfeather, 12 Snowberry Lane, Hollyridge Elementary, 555 0142, pip@example.com"
    once = redact(text, ["Pip"])
    assert redact(once.text, ["Pip"]).text == once.text
