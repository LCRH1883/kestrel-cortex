"""What counts as the same words in a new reading, in English and Korean, with OCR noise (no database)."""

import pytest

from .anchor_match import occurrences, word_edges
from .anchor_proposals import near
from .anchor_match import Part


class Block:
    page, block_key, order = 1, "", 1

    def __init__(self, text):
        self.text = text


def _part(text, quote):
    start = text.index(quote)
    return Part(Block(text), start, start + len(quote))


def _same(old, quote, new):
    part = _part(old, quote)
    return [new[a:b] for a, b in occurrences(new, quote) if word_edges(new, a, b) == part.edges]


@pytest.mark.parametrize(("old", "quote", "new", "found"), [
    ("He paid 100 today", "paid 100", "He paid\n 100 today", ["paid\n 100"]),
    ("He paid 100 today", "paid 100", "He paid 1000 today", []),
    ("Total 1,000 due", "1,000", "Total 1,000,000 due", []),
    ("Total 1,000 due", "1,000", "Total 1,000.50 due", []),
    ("Total 50 due", "50", "Total .50 due", []),
    ("Total 100 due", "100", "Total -100 due", []),
    ("Total 5 due", "5", "Total 5% due", []),
    ("He agreed. Then left", "agreed", "He agreed, then left", ["agreed"]),
    ("It was lawful.", "lawful", "It was unlawful.", []),
    ("임차인은 계약서를 받았다", "계약서", "임차인은  계약서를 받았다", ["계약서"]),
    ("임차인은 계약서를 받았다", "계약서", "임차인은 계약서도 받았다", []),
    ("보증금 100만원을 냈다", "100만원", "보증금 1100만원을 냈다", []),
    ("보증금을 돌려주지 않았다", "돌려주지 않았다", "보증금을 돌려 주지 않았다", []),
])
def test_only_the_same_words_match(old, quote, new, found):
    assert _same(old, quote, new) == found


@pytest.mark.parametrize(("old", "quote", "new", "proposed"), [
    ("Receipt number 0042 was signed", "0042", "Receipt number 0O42 was signed", "0O42"),
    ("The tenant paid the deposit on 5 May.", "paid the deposit on 5 May", "Tbe tenant pald the dep0sit on 6 May.",
     "pald the dep0sit on 6 May."),
    ("임차인은 2024년 3월 1일에 보증금을 지급하였다.", "보증금을 지급하였다", "임차인은 2024년 3월 1일에 보중금을 지급하였다.",
     "보중금을 지급하였다."),
    ("One line about rent.", "about rent", "Entirely different words here", None),
])
def test_near_matches_are_proposed(old, quote, new, proposed):
    part = _part(old, quote)
    found = near(new, part, before=old[:part.start], after=old[part.end:])
    assert (new[found[0]:found[1]] if found else None) == proposed


def test_composed_and_decomposed_hangul_are_proposed_not_followed():
    import unicodedata

    old = "임대인은 보증금을 돌려주었다"
    new = unicodedata.normalize("NFD", old)
    assert _same(old, "보증금을", new) == []
    a, b = near(new, _part(old, "보증금을"), before="", after="")
    assert unicodedata.normalize("NFC", new[a:b]) == "보증금을"
