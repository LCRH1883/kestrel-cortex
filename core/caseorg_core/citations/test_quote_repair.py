"""Putting the source's words back into a quotation. Made-up sentences only."""

import pytest

from .quote_compare import compare
from .quote_repair import restore

SOURCE = "The owner did not agree to the extra cost of the railing."


@pytest.mark.parametrize(("text", "quotation", "source", "expected"), [
    ("He wrote “the owner did agree to the extra cost” (EV-1).", "the owner did agree to the extra cost", SOURCE[:41],
     "He wrote “the owner did not agree to the extra cost” (EV-1)."),
    ("“The owner paid 1000.”", "The owner paid 1000.", "The owner paid 100", "“The owner paid 100.”"),
    ("“agreed then left”", "agreed then left", "agreed, then left", "“agreed, then left”"),
    ("“agreed, then left”", "agreed, then left", "agreed then left", "“agreed then left”"),
    ("“stop all work today until notice”", "stop all work today until notice", "stop all work until notice",
     "“stop all work until notice”"),
    ("“He said yes to them all”", "He said yes to them all", 'He said "no" to them all', "“He said ‘no’ to them all”"),
    ("“계약을 해지했다”", "계약을 해지했다", "계약을 해지하지 않았다", "“계약을 해지하지 않았다”"),
    ("“one two three”", "one two three", "zero two three", "“zero two three”"),
    ("“one two three”", "one two three", "one two four five", "“one two four five”"),
])
def test_only_what_differs_changes(text, quotation, source, expected):
    assert restore(text, quotation, source) == expected
    assert compare(expected.split("“")[1].split("”")[0], source).matched


def test_a_quote_block_keeps_its_lines_and_marks():
    text = "> The owner did agree\n> to the **extra** cost of\n> the railing.\n"
    new = restore(text, "The owner did agree to the extra cost of the railing.", SOURCE, markdown=True, block=True)
    assert new == "> The owner did not agree\n> to the **extra** cost of\n> the railing.\n"


def test_marks_of_the_source_are_not_markdown():
    new = restore("> see the note", "see the note", "see [the] note", markdown=True, block=True)
    assert new == "> see \\[the\\] note"


@pytest.mark.parametrize("text", [
    "“one two three” and “one two three”",  # which one?
    "“one two four”",  # not there any more
    "“one **two** three”",  # formatting would be cut in two
])
def test_nothing_is_guessed(text):
    assert restore(text, "one two three", "one three") is None
