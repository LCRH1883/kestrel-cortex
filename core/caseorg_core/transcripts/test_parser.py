"""The transcript parser on synthetic text: pages, numbered lines, wrapped lines, nothing dropped quietly."""

from . import parser as P
from . import samples as S


def _by_ref(parsed):
    return {(ln.page, ln.line): ln for ln in parsed.lines}


def test_three_pages_with_header_form_feed_and_restart():
    pages, parsed = P.parse_text(S.THREE_PAGES)
    assert [p.number for p in pages] == [44, 45, None]
    assert parsed.page_count == 3 and parsed.unexplained == [] and parsed.warnings == []
    refs = _by_ref(parsed)
    assert sorted({p for p, _ in refs}) == [44, 45, 46]  # page 46 follows 45 though it has no header
    assert len(parsed.lines) == len(S.PAGE_44) + len(S.PAGE_45) - 1 + len(S.PAGE_46)
    assert refs[(45, 1)].speaker == "Q" and refs[(45, 2)].speaker == "A"
    assert refs[(45, 8)].speaker == "MR. OKAFOR"
    assert refs[(44, 2)].speaker == "BY MS. CHEN"
    assert refs[(46, 3)].text == "Q.  When?"


def test_wrapped_line_joins_the_line_above_and_offsets_cover_both():
    pages, parsed = P.parse_text(S.THREE_PAGES)
    line = _by_ref(parsed)[(45, 5)]
    assert parsed.wrapped == 1
    assert line.speaker == "" and line.text.endswith("and I had no reason to doubt it.")
    source = pages[line.page_index - 1].text[line.start:line.end]
    assert source.startswith("week. That was") and source.endswith("had no reason to doubt it.")
    # Line 6 is the next printed number, not the wrapped text.
    assert _by_ref(parsed)[(45, 6)].text.startswith("Q.  Did you check")


def test_offsets_point_at_the_printed_text():
    pages, parsed = P.parse_text(S.THREE_PAGES)
    for ln in parsed.lines:
        if "\n" not in pages[ln.page_index - 1].text[ln.start:ln.end]:
            assert pages[ln.page_index - 1].text[ln.start:ln.end] == ln.text


def test_unexplained_lines_are_counted_not_dropped():
    _pages, parsed = P.parse_text(S.STRAY)
    assert len(parsed.unexplained) == 1 and parsed.unexplained[0].text == "CERTIFIED COPY"
    assert parsed.summary()["unexplained"] == 1
    assert any(w["code"] == "unexplained" for w in parsed.warnings)


def test_long_transcript_has_every_line():
    _pages, parsed = P.parse_text(S.long_transcript(300))
    assert parsed.page_count == 300 and len(parsed.lines) == 7500 and parsed.lines_per_page == 25


def test_text_without_numbers_says_so():
    _pages, parsed = P.parse_text("Just a letter.\nNothing numbered here.\n")
    assert parsed.lines == [] and {w["code"] for w in parsed.warnings} == {"no_lines", "unexplained"}


def test_page_line_references():
    assert P.parse_range("45:12–46:3") == ((45, 12), (46, 3))
    assert P.parse_range("45:12-16") == ((45, 12), (45, 16))
    assert P.parse_range(" 45:12 ") == ((45, 12), (45, 12))
    assert P.parse_range("46:1-45:2") is None and P.parse_range("page 4") is None
    assert P.range_label((45, 12), (46, 3)) == "45:12–46:3" and P.range_label((4, 1), (4, 1)) == "4:1"


def test_exhibit_names():
    assert P.exhibit_names("That is the gate log, Exhibit 4, and exhibit no. 12b.") == ["Exhibit 4", "Exhibit 12B"]


def test_duplicate_and_backwards_numbers_are_reported_without_inventing_a_page():
    pages, parsed = P.parse_text("Page 8\n1 Q. Ready?\n2 A. Yes.\n2 A. Wrong number.\n3 Q. Why?\n2 A. Again.\n4 A. Fine.")
    assert len(pages) == 1 and [(ln.page, ln.line) for ln in parsed.lines] == [(8, i) for i in range(1, 5)]
    assert [line.source_line for line in parsed.unexplained] == [4, 6]


def test_an_unrelated_line_breaks_continuation_and_cannot_be_in_a_single_line_cite():
    pages, parsed = P.parse_text("Page: 27\n 1  A. Delivery.\nUNRELATED FOOTER\n    under seal\n 2  Q. Where?")
    one, two = parsed.lines
    assert (one.page, two.page) == (27, 27)
    assert pages[0].text[one.start:one.end] == one.text == "A. Delivery."
    assert [line.text.strip() for line in parsed.unexplained] == ["UNRELATED FOOTER", "under seal"]


def test_physical_page_crlf_offsets_and_speaker_names_are_preserved():
    raw = "– 13 –\r\n  1  BY MS. O’NEILL:\r\n  2  문: 언제입니까?\r  3  답: 어제요."
    parsed = P.parse_pages([P.Page(1, raw)])
    assert [(line.page, line.speaker) for line in parsed.lines] == [(13, "BY MS. O’NEILL"), (13, "문"), (13, "답")]
    assert all(raw[line.start:line.end] == line.text for line in parsed.lines)
    assert not parsed.unexplained


def test_page_line_bounds_and_grouped_exhibits():
    for raw in ("0:3", "4:00", "1:1-51", "3:1–4:0", "3:51-4:1"):
        assert P.parse_range(raw) is None
    assert P.exhibit_names("Exhibits 2, 3 and A-4, signed 12 May. Exhibit #7.") == [
        "Exhibit 2", "Exhibit 3", "Exhibit A-4", "Exhibit 7",
    ]
