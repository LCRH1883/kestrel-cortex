"""The paragraph finder on made-up decisions. Each sample copies a pattern seen in published decisions."""

import pytest

from caseorg_core.extraction.markdown import blocks_of

from .paragraphs import TextBlock, find_paragraphs

BODY = "The parties disagree about the lease and about what was said at the meeting in the spring of that year."


def lines(*texts, **kw):
    return [TextBlock(key=i, text=t, **kw) for i, t in enumerate(texts)]


def run(*texts, **kw):
    return find_paragraphs(lines(*texts, **kw))


def para(n, text=BODY, style="[{}]"):
    return f"{style.format(n)} {text}"


def own(first, last, style="[{}]"):
    return [para(n, style=style) for n in range(first, last + 1)]


def sure(reading):
    return [int(p.number) for p in reading.paragraphs if p.state == "read"]


def unsure(reading):
    return [(int(p.read_as), p.reason) for p in reading.paragraphs if p.state == "check"]


def sure_places(reading):
    return {int(p.number): p.mark.block for p in reading.paragraphs if p.state == "read"}


# ------------------------------------------------------------------ plain numbering


@pytest.mark.parametrize("style, name", [("[{}]", "bracket"), ("¶ {}", "pilcrow"), ("{}.", "dot"), ("{}", "bare")])
def test_each_style(style, name):
    r = run("Doe v. Roe", "2031 BCSC 9901", "Vancouver", *own(1, 12, style), "Doe J.")
    assert (r.state, r.style, sure(r)) == ("numbered", name, list(range(1, 13)))


def test_ranges_are_exact_and_leave_out_the_number():
    blocks = lines("Heading", "[1] One.", "A quotation.", "[2]  Two. ", "[3] Three.")
    first, second, _ = find_paragraphs(blocks).paragraphs
    text = {b.key: b.text for b in blocks}
    assert [text[s.block][s.start:s.end] for s in first.parts] == ["One.", "A quotation."]
    assert [text[s.block][s.start:s.end] for s in second.parts] == ["Two."]
    assert text[first.mark.block][first.mark.start:first.mark.end] == "[1]"


def test_a_heading_block_is_not_part_of_the_paragraph_before_it():
    blocks = lines(para(1), "The law", para(2), para(3))
    blocks[1] = TextBlock(1, "The law", kind="heading")
    assert [s.block for s in find_paragraphs(blocks).paragraphs[0].parts] == [0]


def test_lines_inside_one_indented_block():
    r = find_paragraphs([TextBlock("L9", "\n".join("    " + t for t in own(1, 5)), kind="preformatted")])
    assert r.state == "numbered" and sure(r) == [1, 2, 3, 4, 5]


def test_the_saved_markdown_copy():
    from caseorg_legal.research.services import _markdown_copy

    meta = {"name": "Doe v. Roe", "citation": "2031 BCSC 9901", "citation2": "", "court": "BCSC", "date": "2031-02-03",
            "url": ""}
    text = "\n".join(["Doe v. Roe", *own(1, 4), "1. The lease is void.", "2. The deposit is returned.", *own(5, 8)])
    raw = _markdown_copy(meta, text, "", "en").decode()
    r = find_paragraphs([TextBlock(b.key, b.text, kind=b.type) for b in blocks_of(raw)])
    assert r.state == "numbered" and sure(r) == list(range(1, 9))


# ------------------------------------------------------------------ quoted from another decision


def test_a_quoted_number_that_is_not_next_stays_inside():
    r = run(*own(1, 6), para(41), para(42), *own(7, 9))
    assert r.state == "numbered" and sure_places(r)[7] == 8
    six = r.paragraphs[5]
    assert len(six.quoted) == 2 and [s.block for s in six.parts] == [5, 6, 7]


def test_a_quoted_number_that_is_also_the_next_one():
    r = run(*own(1, 6), "The judge wrote:", para(7), *own(7, 12))
    assert unsure(r) == [(7, "twice"), (7, "twice")] and sure(r) == [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12]


def test_a_quotation_running_over_several_of_our_numbers():
    r = run(*own(1, 6), "The judge wrote:", *own(7, 9), *own(7, 25))
    # 10 follows a 9 that could be either one, so it is unsure too
    assert {n for n, _ in unsure(r)} == {7, 8, 9, 10} and sure(r) == [*range(1, 7), *range(11, 26)]


def test_a_quoted_number_in_the_place_of_a_lost_one():
    """The court's own [7] was lost; the only [7] left is the quoted one."""
    r = run(*own(1, 6), "The judge wrote:", para(7), "My own words, whose number was lost.", *own(8, 25))
    assert unsure(r) == [(6, "gap"), (7, "quoted")]


def test_a_quotation_that_goes_on_into_a_lost_number():
    r = run(*own(1, 6), "The judge wrote:", para(5), para(6), para(7), "The number here was lost.", *own(8, 12))
    assert 7 not in sure(r) and 6 not in sure(r)


def test_a_quoted_number_after_the_one_that_follows_it():
    """As seen: our [6] lost, [7] ours, then a quoted "[6]" inside 7."""
    r = run(*own(1, 5), "The number of this one was lost.", para(7), "The policy says:", para(6), *own(8, 25))
    assert not {5, 6, 7} & set(sure(r)) and {1, 2, 3, 4, *range(10, 26)} <= set(sure(r))


def test_a_quotation_after_the_last_paragraph_number():
    r = run(*own(1, 6), "The judge wrote:", *own(7, 10), "Doe J.")
    assert sure(r) == [1, 2, 3, 4, 5]


def test_a_quotation_block_settles_which_one_is_ours():
    blocks = lines(*own(1, 6), para(7), *own(7, 10))
    blocks[6] = TextBlock(6, para(7), kind="quote")
    r = find_paragraphs(blocks)
    assert r.state == "numbered" and sure_places(r)[7] == 7


def test_the_judges_name_line_is_not_an_introduction():
    r = run("Reasons for Judgment of the Honourable Madam Justice Roe:", *own(1, 5),
            "Reasons for Judgment of the Honourable Mr. Justice Doe:", *own(6, 8))
    assert r.state == "numbered"


# ------------------------------------------------------------------ lost, inserted and repeated numbers


def test_a_gap_is_not_filled():
    r = run(*own(1, 14), "Text without its number.", *own(16, 30))
    assert unsure(r) == [(14, "gap")] and 15 not in sure(r) and 16 in sure(r)


def test_too_little_after_a_gap():
    r = run(*own(1, 14), *own(16, 17))
    assert not {14, 16, 17} & set(sure(r))


def test_a_number_run_into_a_heading_is_shown_as_unsure():
    r = run("I. Overview [1] The applicant asks for review.", para(2), "B. The test [3] The factors are settled.",
            *own(4, 6), "IV. Disposition [7] The motion is dismissed.")
    assert unsure(r) == [(1, "run_in"), (3, "run_in"), (7, "run_in")] and sure(r) == [2, 4, 5, 6]


def test_a_reference_inside_a_line_is_not_a_paragraph():
    r = run(*own(1, 4), para(5, "The same was said in Doe at [6] The court did not agree."), *own(7, 25))
    assert unsure(r) == [(5, "gap")]


def test_an_inserted_paragraph_makes_the_one_before_unsure():
    r = run(*own(1, 5), "[5A] Added by the corrigendum.", *own(6, 9))
    assert unsure(r) == [(5, "gap")]


def test_a_second_list_is_unsure_even_beyond_the_first():
    r = run(*own(1, 8), "Appendix", *own(1, 12))
    assert sure(r) == list(range(1, 9)) and unsure(r) == [(n, "restart") for n in range(1, 13)]


def test_a_short_list_inside_a_paragraph_is_not_a_second_list():
    r = run(*own(1, 9), "The order below was:", *own(1, 3), *own(10, 14))
    assert r.state == "numbered" and sure(r) == list(range(1, 15))


# ------------------------------------------------------------------ things that look like numbering


def test_notes_at_the_end_do_not_carry_the_numbering_on():
    text = [para(n, f"{BODY}[{n}]") for n in range(1, 6)]
    notes = [f"[{n}] R.S.B.C. 1996, c. {n}." for n in range(1, 9)]
    text[4] += "[6] and[7] so[8]"
    r = run(*text, "Doe J.", *notes)
    assert r.state == "numbered" and sure(r) == [1, 2, 3, 4, 5]


def test_notes_of_an_old_decision_are_not_paragraphs():
    body = [f"{BODY} It was so held.[{n}] {BODY}" for n in range(1, 8)]
    assert run("[1978] 2 SCR 999", *body, *[f"[{n}] [1932] A.C. {n}." for n in range(1, 8)]).state == "none"


def test_a_table_of_contents():
    r = run("Introduction", "[1] - [3]", "Analysis", "[4] - [9]", *own(1, 9))
    assert r.state == "numbered" and sure_places(r)[1] == 4


def test_no_numbers_but_lists_and_statutes():
    r = run("[1984] 2 SCR 999", BODY, BODY, "1. Did the judge err?", "2. If so, what follows?", "3. Costs?", BODY,
            "8. Everyone has the right to be secure.", "10. (1) Subject to subsection (3), a director may enter.", BODY,
            BODY, "1. Everyone is equal.", BODY)
    assert (r.state, r.paragraphs) == ("none", ())


def test_headings_numbered_through_the_whole_decision():
    text = [x for n, h in enumerate(["Facts", "Issues", "Law", "Analysis", "Costs", "Order"], 1)
            for x in (f"{n}. {h}", BODY, BODY)]
    assert run(*text).state == "none"


def test_lists_and_sections_inside_a_decision_numbered_with_dots():
    """As seen: "3. (1) Except as authorized ..." quoted between paragraphs 2 and 3."""
    r = run(*own(1, 2, "{}."), "3. (1) Except as authorized by this Act, no person shall sell a widget to another.",
            "8. In any prosecution the seller must show a licence.", *own(3, 25, "{}."))
    assert 3 not in sure(r) and set(range(5, 26)) <= set(sure(r))


def test_years_amounts_and_dates_with_bare_numbers():
    r = run("2001 SCC 9902", "27376", *own(1, 4, "{}"), "5 March 2001 Letter sent.", "5 boxes", "163. . . .",
            *own(5, 9, "{}"), "2001 was a bad year.")
    assert r.state == "numbered" and sure(r) == list(range(1, 10))


def test_a_stray_one_before_the_numbering():
    r = run("Appeal from", "1 F.C.R. 3, a judgment", BODY, *own(1, 25, "{}"))
    assert 1 not in sure(r) and set(range(3, 26)) <= set(sure(r))


def test_a_name_that_begins_like_a_month():
    r = run(*own(1, 4, "{}"), "5 Décary J.A. based this on the evidence of the parties and the report that was filed.",
            *own(6, 9, "{}"))
    assert r.state == "numbered"


def test_fewer_than_three_is_none():
    assert run(para(1), para(2)).state == "none"
    assert find_paragraphs([]).state == "none"


def test_quoted_numbers_in_a_small_part_of_an_old_decision_are_never_sure():
    r = run(*[BODY] * 30, *own(1, 4), *[BODY] * 30)
    assert sure(r) == []


# ------------------------------------------------------------------ pages and scans


def page(number, rows, ocr=False):
    """rows: (left edge, text). One word box per line is enough: the finder looks at where a line begins."""
    text, words = "", []
    for i, (x, t) in enumerate(rows):
        top = 0.1 + i * 0.8 / len(rows)
        words.append([len(text), len(text) + len(t.split()[0]), x, top, x + 0.02, top + 0.01])
        text += t + "\n"
    return TextBlock(number, text, page=number, ocr=ocr, kind="page", words=words)


def test_a_number_alone_in_the_margin():
    rows = [(0.2, BODY)]
    for n in range(1, 8):
        rows += [(0.1, str(n)), (0.2, BODY), (0.2, BODY)]
    r = find_paragraphs([page(1, rows)])
    assert (r.state, r.style, sure(r)) == ("numbered", "bare", list(range(1, 8)))


def test_page_numbers_are_not_paragraphs():
    pages = [page(n, [(0.5, str(n)), (0.2, BODY), (0.2, BODY), (0.5, f"[{n}]")]) for n in range(1, 12)]
    assert find_paragraphs(pages).state == "none"


def test_an_indented_number_on_a_page_is_a_quotation():
    rows = [(0.1, t) for t in own(1, 6)] + [(0.2, para(7))] + [(0.1, t) for t in own(7, 9)]
    r = find_paragraphs([page(1, rows)])
    assert r.state == "numbered" and r.paragraphs[6].parts[0].start > r.paragraphs[5].quoted[0].start


def test_an_indented_number_with_no_other_is_unsure():
    rows = [(0.1, t) for t in own(1, 6)] + [(0.2, para(7))] + [(0.1, t) for t in own(8, 12)]
    assert 7 not in sure(find_paragraphs([page(1, rows)]))


def test_a_reference_broken_at_the_end_of_a_line():
    rows = [(0.1, t) for t in own(1, 6)] + [(0.1, "as was said in Doe at paras."), (0.1, para(7))]
    rows += [(0.1, t) for t in own(8, 12)]
    assert 7 not in sure(find_paragraphs([page(1, rows)]))


def test_a_scan_needs_both_neighbours():
    rows = [(0.1, t) for t in own(1, 25)]
    rows[4] = (0.1, "[S] " + BODY)  # 5 read as S
    r = find_paragraphs([page(1, rows, ocr=True)])
    assert dict(unsure(r)) == {4: "gap", 6: "scan", 25: "scan"}


def test_paragraph_running_over_two_pages():
    one, two = [(0.1, t) for t in own(1, 3)], [(0.1, "and it ends here."), (0.1, para(4)), (0.1, para(5))]
    third = find_paragraphs([page(1, one), page(2, two)]).paragraphs[2]
    assert third.page == 1 and [s.page for s in third.parts] == [1, 2]
