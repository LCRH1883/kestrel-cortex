"""Common-origin wording rules on synthetic text: quoted chains, copies, and wording that proves nothing."""

from datetime import datetime

import pytest

from .services import origin_compare, origin_quotes, origin_text
from .services.origin_compare import Doc

LETTER = """The north retaining wall was inspected on Tuesday morning after the storm. Two anchors had pulled out of
the rock and water was running behind the drainage board. We stopped the crane, moved the crew to the south side and
asked the engineer to return before anyone works below the wall again. Photographs were taken from the scaffold."""
KOREAN = """지난 화요일 오전에 북쪽 옹벽을 점검했습니다. 앵커 두 개가 암반에서 빠져 있었고 배수판 뒤로 물이 흐르고 있었습니다.
크레인 작업을 멈추고 작업자를 남쪽으로 옮겼으며 기술자가 다시 확인할 때까지 옹벽 아래 작업을 금지했습니다."""


def lines(text):
    return origin_text.lines_of(1, text)


def doc(text, *, email=False, ocr=False):
    return Doc(origin_text.tokens(origin_text.clean(lines(text))), email=email, ocr=ocr)


def body(quote):
    return "\n".join(line.text for line in quote.lines).strip()


HEADERS = [
    "On Mar 4, 2026, at 3:12 PM, Mina Cho <mina@example.test> wrote:",
    "On Wed, 4 Mar 2026 at 15:12, Mina Cho <mina@example.test>\nwrote:",
    "2026년 3월 4일 (수) 오후 3:12, Mina Cho <mina@example.test>님이 작성:",
    "-----Original Message-----\nFrom: Mina Cho <mina@example.test>\nSent: Wednesday, March 4, 2026 3:12 PM\n"
    "To: Site office\nSubject: Wall\n",
    "---------- Forwarded message ---------\nFrom: Mina Cho <mina@example.test>\nDate: Wed, Mar 4, 2026 at 3:12 PM\n"
    "Subject: Wall\nTo: <site@example.test>\n",
    "From: Mina Cho <mina@example.test>\nSent: 2026-03-04 15:12\nTo: Site office\nSubject: Wall\n",
    "-----원본 메시지-----\n보낸 사람: Mina Cho <mina@example.test>\n보낸 날짜: 2026년 3월 4일 수요일 오후 3:12\n"
    "받는 사람: 현장 사무실\n제목: 옹벽\n",
    "--------- 원본 메일 ---------\n보낸사람 : Mina Cho <mina@example.test>\n받는사람 : 현장\n"
    "날짜 : 2026-03-04 (수) 15:12:33\n제목 : 옹벽\n",
]


@pytest.mark.parametrize("header", HEADERS)
@pytest.mark.parametrize("marks", [True, False])
def test_reply_and_forward_headers(header, marks):
    quoted = "\n".join(f"> {row}" for row in LETTER.split("\n")) if marks else LETTER
    own, quotes = origin_quotes.split(lines(f"Please see below.\n\n{header}\n{quoted}"))
    assert "\n".join(line.text for line in own).strip() == "Please see below."
    [quote] = quotes
    assert body(quote) == LETTER
    assert quote.addresses == {"mina@example.test"}
    assert (datetime(2026, 3, 4, 15, 12), True) in quote.when
    # The heading is in the reader's own clock: 15:12 in Vancouver, 23:12 UTC.
    assert origin_quotes.time_matches(quote.when, datetime(2026, 3, 4, 23, 12, 40)) == "exact"
    assert origin_quotes.time_matches(quote.when, datetime(2026, 3, 4, 23, 19)) == "no"


def test_nested_quotes_and_replies_between_the_lines():
    text = ("I disagree.\n\nOn Mar 5, 2026, at 9:00 AM, Bo Lee <bo@example.test> wrote:\n> The wall was fine.\n>\n"
            "> On Mar 4, 2026, at 3:12 PM, Mina Cho <mina@example.test> wrote:\n>> Two anchors had pulled out.\n"
            ">> Water was running.\n> It was dry.\n\nIt was not dry.\n\n> I looked on Monday.\n")
    own, quotes = origin_quotes.split(lines(text))
    assert [line.text for line in own if line.text] == ["I disagree.", "It was not dry."]
    outer, inner = quotes
    assert (outer.depth, inner.depth) == (1, 2)
    assert [row for row in body(outer).split("\n") if row] == ["The wall was fine.", "It was dry.", "I looked on Monday."]
    assert body(inner).split("\n") == ["Two anchors had pulled out.", "Water was running."]


def test_nested_outlook_blocks_without_marks():
    text = ("See below.\n\nFrom: Bo Lee <bo@example.test>\nSent: March 5, 2026 9:00 AM\nTo: Ann\nSubject: RE: Wall\n\n"
            "The wall was fine.\n\n보낸 사람: 조민아 <mina@example.test>\n보낸 날짜: 2026년 3월 4일 오후 3:12\n받는 사람: Bo\n"
            "제목: 옹벽\n\n앵커 두 개가 빠졌습니다.\n")
    _, quotes = origin_quotes.split(lines(text))
    assert [body(q) for q in quotes] == ["The wall was fine.", "앵커 두 개가 빠졌습니다."]
    assert origin_quotes.names_match(quotes[1], [("조민아", "other@example.test")]) is True
    assert origin_quotes.names_match(quotes[1], [("Bo Lee", "bo@example.test")]) is False


def test_ordinary_sentences_are_not_headings():
    text = "From: the north side you can see it.\nHe wrote:\nNothing was said to the crew.\nDate: unknown to me."
    own, quotes = origin_quotes.split(lines(text))
    assert not quotes and len(own) == 4


@pytest.mark.parametrize("original", [LETTER, KOREAN])
def test_quote_trimmed_and_altered(original):
    rows = original.split("\n")
    trimmed = doc("\n".join(["[...]", rows[1]]), email=True)
    match = origin_compare.quoted(trimmed, doc(original, email=True), named=True, when="exact")
    assert match.share > 0.95 and match.other_share < 0.9
    altered = doc(original.replace("Two", "No").replace("두 개", "한 개"), email=True)
    match = origin_compare.quoted(altered, doc(original, email=True), named=True, when="exact")
    assert 0.6 < match.share < 1
    assert not origin_compare.quoted(altered, doc("Lunch is at noon today, bring your own chair please.", email=True),
                                     named=True, when="exact")


def test_short_quote_needs_a_heading_that_fits():
    quote, email = doc("Yes, we agree.", email=True), doc("Hello. Yes, we agree.\nSee you.", email=True)
    assert origin_compare.quoted(quote, email, named=True, when="exact")
    assert not origin_compare.quoted(quote, email, named=None, when="")
    assert not origin_compare.quoted(quote, email, named=False, when="exact")


# ------------------------------------------------------------------ similar content


@pytest.mark.parametrize("text", [LETTER, KOREAN])
def test_resaved_scanned_and_pasted_copies(text):
    original = doc(text)
    assert origin_compare.similar(original, doc(" ".join(text.split()))).share == 1
    # A scan misreads letters here and there.
    scan = text.replace("rock", "r0ck").replace("crane", "crarie").replace("scaffold", "scaffo1d").replace("앵커", "앵거")
    assert origin_compare.similar(original, doc(scan, ocr=True))
    # Pasted into the middle of a longer note.
    around = " ".join(f"Note {n} about ladder {n * 7} and gate colour {n * 3} today." for n in range(30))
    pasted = origin_compare.similar(original, doc(f"{around}\n\n{text}\n\n{around[::-1]}"))
    assert pasted.share == 1 and pasted.other_share < 0.5


def test_a_long_scan_with_many_misread_words_is_still_a_copy():
    words = [f"{'wall gate crane rock drain'.split()[n % 5]}{chr(97 + n // 26 % 26)}{chr(97 + n % 26)}{n % 7}" for n in range(4000)]
    misread = [f"{w[:-1]}x" if n % 9 == 0 else "~" if n % 400 == 0 else w for n, w in enumerate(words)]
    assert origin_compare.similar(doc(" ".join(words)), doc(" ".join(misread), ocr=True)).share > 0.9


DISCLAIMER = """This e-mail and any attachments are confidential and may be privileged. They are intended solely for
the named recipient. If you received this message in error, notify the sender and delete it. Unauthorized use,
disclosure or copying is prohibited. Please consider the environment before printing this e-mail."""
DISCLAIMER_KO = """본 메일은 지정된 수신인만을 위한 것이며 기밀 정보를 포함할 수 있습니다. 수신인이 아닌 경우 무단 사용, 복사,
배포가 금지되어 있습니다. 잘못 수신하신 경우 발신인에게 알리고 삭제하여 주시기 바랍니다."""
SIGNATURE = """Kind regards,
Mina Cho, P.Eng.
Senior Project Manager
Granite Peak Example Builders Ltd.
100 Example Street, Suite 200
Tel: 604-555-0100 | mina@example.test"""
# A house footer no wording rule knows.
FOOTER = """Granite Peak Example Builders has been putting up homes, schools and bridges across the valley since 1984.
Ask us about our award winning apprenticeship programme, our spring barbecue and the new showroom beside the old
railway station, open every day except Sunday from nine until five with free parking behind the building."""


def test_signatures_and_disclaimers_do_not_count():
    for tail in (SIGNATURE, DISCLAIMER, DISCLAIMER_KO, f"{SIGNATURE}\n\n{DISCLAIMER}\n\n{DISCLAIMER_KO}"):
        a = doc(f"Tuesday works for me.\n\n{tail}", email=True)
        b = doc(f"The invoice is attached.\n\n{tail}", email=True)
        assert a.weight <= 16
        assert not origin_compare.similar(a, b)


@pytest.mark.parametrize("email", [True, False])
def test_unknown_footer_and_letterhead_do_not_count(email):
    first, second = "Tuesday works for me.", "The invoice is attached for your review."
    assert not origin_compare.similar(doc(f"{first}\n\n{FOOTER}", email=email), doc(f"{second}\n\n{FOOTER}", email=email))
    assert not origin_compare.similar(doc(f"{FOOTER}\n\n{first}", email=email), doc(f"{FOOTER}\n\n{second}", email=email))


TERMS = """The Contractor shall supply all labour, tools and materials needed for the work described above and shall
keep the site clean each day. The Owner shall pay each invoice within thirty days after it is received. Either party
may end this contract by giving ten days written notice. The Contractor shall carry liability insurance for the whole
of the work and shall repair defects reported within one year after completion at its own cost."""


def contract(who, when, price):
    return f"This contract is made on {when} between Orchard Example Homes and {who} for the sum of ${price}.\n{TERMS}"


def test_standard_contract_filled_in_twice_does_not_count():
    a = contract("Birch Roofing", "March 4, 2026", "18,500")
    b = contract("Delta Plumbing", "June 19, 2026", "7,250")
    assert not origin_compare.similar(doc(a), doc(b))
    assert not origin_compare.similar(doc(a, ocr=True), doc(b, ocr=True))
    # The same terms under different descriptions of the work.
    work_a = "Replace the roof membrane, flashings and two skylights over the east wing before winter."
    work_b = "Install new copper pipe, a pressure valve and four taps in the basement laundry room."
    assert not origin_compare.similar(doc(f"{work_a}\n\n{TERMS}"), doc(f"{work_b}\n\n{TERMS}"))
    # The same signed contract saved again still does.
    assert origin_compare.similar(doc(a), doc(a.replace("\n", " ")))
    # A clause many documents carry is standard wording unless the items are otherwise identical.
    assert origin_compare.similar(doc(TERMS), doc(a))
    assert not origin_compare.similar(doc(TERMS), doc(a), widespread=True)
    assert origin_compare.similar(doc(TERMS), doc(TERMS), widespread=True)


def test_page_headers_repeated_on_each_page_are_left_out():
    rows = []
    for page in range(1, 4):
        text = f"Example Builders Weekly Report\nUnique text number {page} about gate {page * 13}\nPage {page} of 3"
        rows += origin_text.lines_of(page, text, page)
    left = [line.text for line in origin_text.clean(rows)]
    assert left == [f"Unique text number {p} about gate {p * 13}" for p in (1, 2, 3)]


def test_words_keep_their_place_in_the_reading():
    text = "The retain-\ning wall.  KIND WORDS\n"
    found = origin_text.tokens(lines(text))
    assert found[1].norm == "retaining" and text[found[2].start:found[2].end] == "wall"
