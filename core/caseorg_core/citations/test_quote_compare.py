"""The same words or not: a table of cases, no database. Made-up text only."""

import pytest

from .quote_compare import ABSENT, CHANGED, SAME, SAME_MARKED, SOURCE, YOURS, compare, places, read
from .quote_words import fold

PAGE = (
    "The tenant shall pay rent of $1,000 on the first day of each month.\n"
    "The landlord did not agree to the repairs, and never replied to the agree-\n"
    "ment of 12 March 2024. The self-\n"
    "employed plumber said \"the pipe is old\" - nothing more. He paid 100 dollars."
)

SAME_CASES = [
    ("runs of spaces and line breaks", "shall  pay\nrent   of $1,000"),
    ("capitals", "THE LANDLORD did not agree"),
    ("curly quotation marks and a long dash", "said “the pipe is old” — nothing more"),
    ("other quotation marks", "said 'the pipe is old' – nothing more"),
    ("a doubled dash", "old\" -- nothing more"),
    ("quote markers and Markdown marks", "> The landlord **did not** agree\n> to the _repairs_"),
    ("a final full stop that is not there", "The landlord did not agree."),
    ("a final comma", "to the repairs,"),
    ("a word split at a line end", "replied to the agreement of 12 March 2024"),
    ("a hyphen that belongs, split at a line end", "The self-employed plumber"),
    ("the line-end split copied with it", "replied to the agree-\n> ment of 12"),
    ("both hyphens at once", "agreement of 12 March 2024. The self-employed plumber"),
    ("an ellipsis at the end only", "The tenant shall pay rent …"),
    ("a number on its own", "paid 100"),
]


@pytest.mark.parametrize(("why", "quotation"), SAME_CASES, ids=[c[0] for c in SAME_CASES])
def test_same_words(why, quotation):
    found = compare(quotation, PAGE)
    assert found.matched, (why, found)
    assert not found.hides_negation


CHANGED_CASES = [
    ("a dropped not", "The landlord did agree to the repairs"),
    ("a dropped not in a few words", "landlord did agree"),
    ("another number", "He paid 1000 dollars"),
    ("a number with more after the point", "He paid 100.50 dollars"),
    ("part of a longer number", "pay rent of $1,00"),
    ("one word for another", "The tenant shall pay rent of $1,000 on the last day of each month"),
    ("a word added", "The landlord did not ever agree to the repairs"),
    ("a comma dropped inside", "agree to the repairs and never replied"),
    ("words left out without a mark", "The tenant shall pay rent on the first day of each month"),
]


@pytest.mark.parametrize(("why", "quotation"), CHANGED_CASES, ids=[c[0] for c in CHANGED_CASES])
def test_changed_words(why, quotation):
    found = compare(quotation, PAGE)
    assert found.result == CHANGED, (why, found)
    assert found.parts and found.source_words


def test_the_difference_names_both_wordings():
    found = compare("The tenant shall pay rent of $1,000 on the last day of each month", PAGE)
    assert [(p.kind, p.text) for p in found.parts if p.kind != "same"] == [(YOURS, "last"), (SOURCE, "first")]
    assert found.source_words == "The tenant shall pay rent of $1,000 on the first day of each month"
    assert read(PAGE).text[found.start:found.end] == found.source_words


def test_a_changed_first_or_last_word_is_shown_without_the_text_around_it():
    found = compare("A landlord did not agree to the repair", PAGE)
    assert found.source_words == "The landlord did not agree to the repairs"
    assert [(p.kind, p.text) for p in found.parts] == [
        (YOURS, "A"), (SOURCE, "The"), ("same", "landlord did not agree to the"), (YOURS, "repair"), (SOURCE, "repairs")]


@pytest.mark.parametrize(("quotation", "warns"), [
    ("The landlord did agree to the repairs", True),
    ("The landlord did not agree to the repair works", False),
])
def test_a_changed_not_is_pointed_out(quotation, warns):
    found = compare(quotation, PAGE)
    assert found.result == CHANGED and found.hides_negation is warns


@pytest.mark.parametrize("mark", ["…", "...", ". . .", "[…]", "[...]", "...."])
def test_words_left_out_with_a_mark(mark):
    found = compare(f"The tenant shall pay rent {mark} on the first day", PAGE)
    assert found.result == SAME_MARKED and found.left_out == ("of $1,000",) and not found.hides_negation


def test_left_out_words_with_a_not_are_pointed_out():
    found = compare("The landlord … agree to the repairs", PAGE)
    assert found.result == SAME_MARKED and found.hides_negation and found.left_out == ("did not",)


def test_pieces_must_follow_in_order():
    assert not compare("on the first day of each month … The tenant shall pay rent", PAGE).matched


def test_the_nearest_pieces_are_taken():
    page = "The owner came. The owner did not pay. The owner came and left early."
    found = compare("The owner … left early", page)
    assert found.left_out == ("came and",) and not found.hides_negation


def test_an_ellipsis_of_the_source_itself_is_not_a_gap():
    found = compare("well … I think so", "He said: well... I think so.")
    assert found.result == SAME and not found.left_out


@pytest.mark.parametrize(("quotation", "warns"), [
    ("[T]he landlord did not agree", False),
    ("[t]he landlord did not agree", False),
    ("[The owner] did not agree to the repairs", False),
    ("The landlord [Ms. Park] did not agree", False),
    ("The landlord did not agree to the repair[s]", False),
    ("the landlord did not agree [sic] to the repairs", False),
    ("The landlord [did] agree to the repairs", True),
    ("The tenant shall [not] pay rent", True),
])
def test_marked_changes_in_brackets(quotation, warns):
    found = compare(quotation, PAGE)
    assert found.result == SAME_MARKED and found.in_brackets and found.hides_negation is warns, found


def test_words_around_a_bracket_must_match():
    assert compare("[The landlord] did gladly agree to the repairs", PAGE).result == CHANGED


def test_brackets_of_the_source_itself_are_not_a_change():
    found = compare("Smith v. Jones, [2008] 1 SCR 157", "See Smith v Jones and Smith v. Jones, [2008] 1 SCR 157.")
    assert found.result == SAME and not found.in_brackets


@pytest.mark.parametrize("quotation", [
    "The heating stopped working in the winter", "completely unrelated", "rent", "", "“”", "...",
])
def test_own_words_are_not_called_changed(quotation):
    expected = SAME if quotation == "rent" else ABSENT
    assert compare(quotation, PAGE).result == expected


def test_nothing_to_compare_with():
    assert compare("The tenant shall pay", "").result == ABSENT


def test_paragraphs_of_a_quotation_may_have_words_between_them():
    kept = "> The tenant shall pay rent of $1,000 on the first day of each month.\n\n> He paid 100 dollars."
    found = compare(kept, PAGE)
    assert found.result == SAME_MARKED and found.hides_negation, "what was between them says not"
    assert compare(kept.replace("\n\n", "\n"), PAGE).result == CHANGED, "without a new paragraph it is one sentence"


KO = "임대인은 계약 해지를 통보하지 않았다. 임차인은 2024년 3월 12일에 1,000,000원을 지급하였다."


@pytest.mark.parametrize(("quotation", "result"), [
    ("임차인은 2024년 3월 12일에 1,000,000원을 지급하였다", SAME),
    ("임대인은 계약 해지", SAME),  # the particle belongs to the writer's sentence
    ("계약 해지를 통보하지 않았다.", SAME),
    ("임대인은 계약 해지를 통보하였다", CHANGED),
    ("임차인은 2024년 3월 12일에 1,000원을 지급하였다", CHANGED),
    ("임대인은 계약", SAME),
    ("임대인은 계", ABSENT),  # part of a word is not a word
    ("임대인은 … 통보하지 않았다", SAME_MARKED),
])
def test_korean(quotation, result):
    assert compare(quotation, KO).result == result


def test_korean_from_a_mac_and_a_not_left_out():
    import unicodedata

    assert compare(unicodedata.normalize("NFD", "계약 해지를 통보하지 않았다"), KO).result == SAME
    assert compare("임대인은 계약 … 임차인은", KO).hides_negation


def test_chinese_and_japanese_need_no_spaces():
    assert compare("契約を解除", "甲は契約を解除しなかった。").result == SAME


def test_ligatures_and_invisible_characters():
    assert compare("the final office file", "the \ufb01nal of\ufb01ce \u200b\ufb01le").result == SAME
    assert compare("the agreement stands", "the agree\u00ad\nment stands").result == SAME


def test_one_page_many_quotations_and_every_place():
    page = read(["The rent is due. The rent", "is due. The rent is due."])
    spans = places("The rent is due", page)
    assert len(spans) == 3
    assert [page.part_of(start) for start, _ in spans] == [0, 0, 1]
    assert places("the rent was due", page) == []


def test_fold_is_one_plain_line():
    assert fold("> The Owner’s\n>  “plan” — A") == "the owner's \"plan\" - a"


def test_a_long_page_is_compared_quickly():
    import time

    page = read(" ".join(f"word{i % 997} and thing{i % 13}." for i in range(20_000)))
    began = time.perf_counter()
    for i in range(50):
        compare(f"word{i} and thing{i % 13}. word{i + 1} and stuff", page)
        compare(f"thing{i} … word{i}", page)
    assert time.perf_counter() - began < 10
