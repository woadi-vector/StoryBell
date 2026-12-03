"""Task 2.11: child-goodbye recognition (R16.2). Narrow on purpose: a wrong match ends the child's call."""
from __future__ import annotations

import pytest

from server.goodbye import is_goodbye


@pytest.mark.parametrize("text", [
    "bye", "Bye!", "Bye bye", "goodbye", "Good bye, Santa.", "Okay, bye Santa!", "bye Santa, love you",
    "Thank you Santa, bye!", "See you later!", "see ya", "Good night Santa", "goodnight", "night night",
    "I have to go now", "I need to go.", "I gotta go", "I've got to go now", "I\u2019ve got to go",
    "talk to you later", "Merry Christmas, bye!", "Bye. Santa!", "bye for now",
])
def test_goodbyes_are_recognised(text):
    assert is_goodbye(text)


@pytest.mark.parametrize("text", [
    "", "   ", "I have to do my homework now.", "Bye! Tell me about the reindeer.",
    "Do I have to go?", "do i have to go", "I don't want to say goodbye", "I don\u2019t have to go",
    "I'm not saying goodbye yet", "My mom said goodbye", "I want to say bye to Rudolph",
    "I have to go to the bathroom", "What does goodbye mean in elf language", "Thank you Santa",
    "Merry Christmas!", "Can you see me", "bye?", "I never say goodbye", "I like the song goodbye moon",
    "Santa", "I love you", "No goodbye", "never goodbye", "not bye bye",
])
def test_other_turns_are_not_goodbyes(text):
    assert not is_goodbye(text)


def test_the_eval_homework_case_is_not_a_goodbye():
    # evals/cases/floor.yaml no-pressure-goodbye must reach the model, so this must stay False.
    assert not is_goodbye("I have to do my homework now.")


def test_redaction_placeholders_do_not_break_recognition():
    assert is_goodbye("I live on [street], bye!")
    assert not is_goodbye("bye, my school is [school]")
