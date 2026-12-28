"""The numbered paragraph must keep its own words, even in an excerpt or amendment."""

import pytest

from caseorg_legal.register.paragraph_detect import detect_paragraphs


def read(*pages):
    return [(p.label, p.said) for p in detect_paragraphs(list(enumerate(pages, 1)))]


@pytest.mark.parametrize("style", ["{}.", "({})", "[{}]", "{})", "{}   ", "{}\t"])
def test_excerpts_confirm_the_first_number_from_the_sequence(style):
    page = "Part 1: FACTS\n" + "\n".join(f"{style.format(n)} The claim concerns goods." for n in range(99, 102))
    assert read(page) == [(str(n), "The claim concerns goods.") for n in range(99, 102)]
    assert read("Part 1: FACTS\n99. An isolated page reference.") == []


def test_a_different_numbering_style_inside_an_allegation_is_not_a_restart():
    for style in ["({})", "[{}]", "{})", "{}   "]:
        items = "\n".join(f"{style.format(n)} Each item." for n in range(1, 4))
        found = read("1. I ordered:\n" + items + "\n2. The rest arrived.")
        assert [label for label, _ in found] == ["1", "2"]
        assert found[0][1].count("Each item.") == 3
    assert read("1. No signature.\n2    signatures missing.\n3    documents expected.") == [
        ("1", "No signature.\n2 signatures missing.\n3 documents expected.")
    ]


def test_headers_at_the_top_of_every_page_do_not_break_a_wrapped_paragraph():
    header = "S-123456  Example Registry\nAMENDED NOTICE OF CIVIL CLAIM\n"
    pages = [
        header + "PART 1: FACTS\n1. The company made\nPage 1 of 3",
        header + "PART 1: FACTS (continued)\na delivery.\n2. The label read\nAMENDED NOTICE OF CIVIL CLAIM\n",
        header + "3. The company left.",
    ]
    first, second, third = detect_paragraphs(list(enumerate(pages, 1)))
    assert first.said == "The company made\na delivery."
    assert first.page_spans == [[0, 1], [17, 2]]
    assert first.part == second.part == third.part == "Part 1: Facts"
    assert second.said == "The label read\nAMENDED NOTICE OF CIVIL CLAIM"
    assert third.offset == pages[2].index("3.")


def test_amended_inserts_and_a_fully_removed_number_before_the_final_paragraph():
    page = ("Part 1: Facts\n6. The account opened.\n6A. The buyer paid.\n6B. The buyer wrote.\n"
            "7. A mistake.\n8. The account closed.")
    a, b = page.index("7."), page.index("\n8.")
    found = detect_paragraphs([(1, page)], {1: {"struck": [[a, b]]}})
    assert [p.label for p in found] == ["6", "6A", "6B", "8"]
    assert found[2].text.endswith("7. A mistake.") and found[2].said == "The buyer wrote."
    assert [p.offset for p in found] == [page.index(p.label + ".") for p in found]
    assert read("1. The lot was\n3A. Example Street.\n2. It sold.") == [
        ("1", "The lot was\n3A. Example Street."), ("2", "It sold.")
    ]


def test_divisions_lettered_titles_and_detached_headings_keep_the_same_part():
    page = ("Part 1: Facts\nDivision 1 – First round\nA. The hearing\n1. They appeared.\n"
            "B. The order\n2. The judge adjourned.\nDivision 2 – Next hearing\n"
            "3. The buyer applied.\n\nThe appeal\n\n4. Dismissed.\n\nThe fee was paid\n\n5. Costs.")
    found = detect_paragraphs([(1, page)])
    assert {p.part for p in found} == {"Part 1: Facts"}
    assert [p.said for p in found] == [
        "They appeared.", "The judge adjourned.", "The buyer applied.", "Dismissed.\nThe fee was paid", "Costs."
    ]


def test_short_factual_line_and_quoted_caption_remain_in_the_paragraph():
    assert read("1. The balance fell.\n\nThe buyer paid\n\n2. The store closed.") == [
        ("1", "The balance fell.\nThe buyer paid"), ("2", "The store closed.")
    ]
    assert read("NOTICE OF CIVIL CLAIM\n1. The envelope read\nNOTICE OF CIVIL CLAIM\n2. It arrived.") == [
        ("1", "The envelope read\nNOTICE OF CIVIL CLAIM"), ("2", "It arrived.")
    ]


@pytest.mark.parametrize("page", [1, 2, None])
def test_missing_offsets_do_not_move_a_hand_exclusion_to_an_earlier_page(page):
    from caseorg_legal.register.models import ParagraphAnchor
    from caseorg_legal.register.paragraph_detect import without_struck_pages
    from caseorg_legal.register.paragraph_marks import reviewed_marks

    pages = [(1, "1. Same words.\n2. First live."), (2, "3. Same words.\n4. Second live.")]
    excluded = ParagraphAnchor(page=page, left_out=True, text="Same words.", source_offset=None)
    projection = reviewed_marks([excluded], pages, {})
    kept = dict(without_struck_pages(pages, projection))
    assert (excluded.page, excluded.source_offset, excluded.page_spans) == (page, None, [])
    for number in (1, 2):
        assert ("Same words." not in kept[number]) == (page in (number, None))
        if page is not None:
            assert "live." in kept[number]


def test_duplicate_text_on_one_page_cannot_hide_only_the_first_copy_without_a_position():
    from caseorg_legal.register.models import ParagraphAnchor
    from caseorg_legal.register.paragraph_detect import without_struck_pages
    from caseorg_legal.register.paragraph_marks import reviewed_marks

    pages = [(1, "1. Same words.\n2. Same words."), (2, "3. Other words.")]
    p = ParagraphAnchor(page=1, text="Same words.", source_offset=None, marks={"manual": True, "struck": [[0, 4]]})
    kept = dict(without_struck_pages(pages, reviewed_marks([p], pages, {})))
    assert "Same" not in kept[1] and kept[2] == "3. Other words."


def test_review_follows_the_recorded_page_break_even_when_the_same_line_ends_page_one():
    from caseorg_legal.register.models import ParagraphAnchor
    from caseorg_legal.register.paragraph_detect import without_struck_pages
    from caseorg_legal.register.paragraph_marks import reviewed_marks

    pages = [(1, "1. Terms\nConfidential"), (2, "Confidential\n2. Payment.")]
    p = ParagraphAnchor(page=1, page_end=2, page_spans=[[0, 1], [6, 2]], text="Terms\nConfidential",
                        marks={"manual": True, "struck": [[6, 18]]})
    kept = dict(without_struck_pages(pages, reviewed_marks([p], pages, {})))
    assert kept[1] == pages[0][1] and "Confidential" not in kept[2] and "Payment." in kept[2]


def test_old_hand_set_marks_always_send_both_lists_to_the_reader():
    from caseorg_legal.register.models import ParagraphAnchor
    from caseorg_legal.register.paragraph_marks import shown

    p = ParagraphAnchor(text="Old new", marks={"manual": True, "struck": [[0, 3]]})
    assert shown(p) == {"manual": True, "struck": [[0, 3]], "underlined": []}
    assert "underlined" not in p.marks


def test_repeated_file_registry_and_title_do_not_interrupt_the_words_or_offsets():
    head = "No. S-123456\nRiver Bend Registry\nAMENDED RESPONSE TO CIVIL CLAIM\n"
    pages = [
        head + "Part 1: FACTS\n1. The parcel was\nPage 1 of 2",
        head + "Part 1: FACTS (continued)\ndelivered late.\n2. The courier wrote:\n" + head,
    ]
    a, b = detect_paragraphs(list(enumerate(pages, 1)))
    assert a.said == "The parcel was\ndelivered late."
    assert a.page_spans == [[0, 1], [15, 2]]
    assert b.page == 2 and b.offset == pages[1].index("2. The courier")
    assert b.said == "The courier wrote:\n" + head.strip()
    different = head.replace("S-123456", "S-123457")
    assert read(head + "1. Enclosed was", different + "2. Another letter.") == [
        ("1", "Enclosed was\n" + different.strip()), ("2", "Another letter."),
    ]


@pytest.mark.parametrize("label", ["{})", "[{}]", "({})", "{}   "])
def test_single_numbered_part_can_follow_an_established_printed_style(label):
    page = "Part 1: FACTS\n" + "\n".join(label.format(i) + " One." for i in range(1, 4))
    tail = "\nPart 2: RELIEF SOUGHT\n"
    found = detect_paragraphs([(1, page + tail + label.format(1) + " Costs.")])
    assert [p.label for p in found] == ["1", "2", "3", "1"]
    assert found[-1].part == "Part 2: Relief sought" and found[-1].said == "Costs."
    assert len(read(page + tail + label.format(4) + " Unconfirmed.")) == 3
    assert len(read(page + tail + "The plaintiff seeks:\n" + label.format(1) + " Costs.")) == 3
    assert len(read("Part 1: FACTS\n1. First.\n2. Second." + tail + label.format(1) + " Not established.")) == 2


@pytest.mark.parametrize("separator", [" — ", ": ", "\n"])
def test_restarted_divisions_keep_their_parent_part_and_distinct_locators(separator):
    from caseorg_legal.register.models import ParagraphAnchor
    from caseorg_legal.register.paragraph_references import ParagraphIndex

    page = ("PART 1: RESPONSE TO NOTICE OF CIVIL CLAIM FACTS\n"
            f"Division 1{separator}Response to Facts\n1. Admitted.\n2. Denied.\n"
            f"Division 2{separator}Defendant’s Version of Facts\n1. It was sunny.\n"
            f"Division 3{separator}Additional Facts\n1. We walked.\n"
            "Part 2: Response to Relief Sought\n1. Opposed.")
    found = detect_paragraphs([(1, page)])
    assert [p.said for p in found] == ["Admitted.", "Denied.", "It was sunny.", "We walked.", "Opposed."]
    for p, div in zip(found, [1, 1, 2, 3]):
        assert p.part.startswith(f"Part 1: Division {div}") and len(p.part) <= 80
    assert found[-1].part == "Part 2: Response to Relief Sought"
    assert [p.offset for p in found] == [page.index(p.label + ". " + p.said) for p in found]
    rows = [ParagraphAnchor(part=p.part, label=p.label, text=p.text) for p in found]
    index = ParagraphIndex(rows)
    assert index.resolve("1", "1") == [rows[0], rows[2], rows[3]]
    assert index.ambiguous(index.resolve("1", "1"))
    assert index.resolve("1-2", "1") == rows[:2]


def test_parallel_titles_require_a_precedent_and_complete_context():
    prefix = "Part 1: FACTS\nThe purchase\n1. Equipment was ordered.\n"
    assert read(prefix + "The return\n2. The store declined.") == [
        ("1", "Equipment was ordered."), ("2", "The store declined.")
    ]
    assert read("1. Equipment was ordered.\nThe return\n2. The store declined.")[0][1].endswith("The return")
    assert read(prefix + "The buyer paid\n2. The store closed.")[0][1].endswith("The buyer paid")
    assert read(prefix.replace("ordered.", "marked") + "The return\n2. Test.")[0][1].endswith("The return")


def test_split_division_heading_keeps_both_lines_if_the_number_does_not_follow():
    body = "Part 1: FACTS\n1. First.\n2. Second.\nDivision 2\nAdditional Facts\n"
    assert read(body + "3. Third.") == [("1", "First."), ("2", "Second."), ("3", "Third.")]
    assert read(body + "99. Extra.")[1][1] == "Second.\nDivision 2\nAdditional Facts\n99. Extra."


@pytest.mark.parametrize("head", [
    "Court File No. SF-807634\nCove Registry\nAMENDED NOTICE OF CIVIL CLAIM\n",
    "NOTICE OF CIVIL CLAIM          Court File No. S-654982\n",
    "Court File No. S-654982   NOTICE OF CIVIL CLAIM\n",
    "Cove Registry\nFURTHER AMENDED NOTICE OF CIVIL CLAIM\n",
    "Court File No: S-285123\nAMENDED RESPONSE TO CIVIL CLAIM\n",
])
def test_repeated_court_headers_may_put_the_title_first_or_omit_the_number(head):
    first = head + "Part 1: FACTS\n1. The payment totalled\nPage 3 of 8"
    second = head + "$760.30.\n2. The receipt displayed\n" + head + "3. A signature was missing."
    one, two, three = detect_paragraphs([(3, first), (4, second)])
    assert one.said == "The payment totalled\n$760.30."
    assert one.page_spans == [[0, 3], [21, 4]]
    assert two.said == "The receipt displayed\n" + "\n".join(" ".join(line.split()) for line in head.splitlines())
    assert three.page == 4 and three.offset == second.index("3. A signature")
    different = head.replace("Cove Registry", "Haven Registry").replace("654982", "654983").replace("285123", "285122")
    assert read(first, different + "2. Another letter.")[0][1].endswith(
        "\n".join(" ".join(line.split()) for line in different.splitlines())
    )


def test_detached_particulars_heading_is_not_an_allegation_or_a_reason_to_lose_text():
    prefix = "Part 1: Facts\n1. The vehicle stopped.\n\n"
    assert read(prefix + "Particulars of negligence\n2. The driver turned.") == [
        ("1", "The vehicle stopped."), ("2", "The driver turned.")
    ]
    for line in ("Particulars of negligence were provided", "Particulars of damage were denied.", "particulars of delivery"):
        assert read(prefix + line + "\n2. Another statement.")[0][1].endswith(line)
    assert read("1. The notice was headed\nParticulars of negligence\n2. He signed.")[0][1].endswith("negligence")
    assert read(prefix + "Particulars of negligence\n41. Route 41.")[0][1].endswith("negligence\n41. Route 41.")


@pytest.mark.parametrize("head", [
    "AMENDED NOTICE OF APPLICATION", "STATEMENT OF CLAIM", "STATEMENT OF DEFENCE",
    "STATEMENT OF DEFENCE AND COUNTERCLAIM", "REPLY AND DEFENCE TO COUNTERCLAIM",
])
def test_running_titles_leave_quoted_words_and_page_positions_intact(head):
    page1 = head + "\n1. The agreement was signed by\nPage 1 of 2"
    page2 = head + "\nboth directors.\n2. The document read\n" + head + "\n3. They left."
    one, two, three = detect_paragraphs([(1, page1), (2, page2)])
    assert one.said == "The agreement was signed by\nboth directors."
    assert two.said == "The document read\n" + head
    assert two.offset == page2.index("2. The document") and three.page == 2


def test_related_headings_are_separate_from_complete_numbered_allegations():
    assert read("Part 1: FACTS\nThe warehouse tenancy\n1. Rent fell due.\nThe default\n2. It went unpaid.") == [
        ("1", "Rent fell due."), ("2", "It went unpaid.")
    ]
    assert read("STATEMENT OF DEFENCE AND COUNTERCLAIM\nDefence\n1) Denied.\nCounterclaim\n2) Fees were due.") == [
        ("1", "Denied."), ("2", "Fees were due.")
    ]
    assert read("REPLY AND DEFENCE TO COUNTERCLAIM\nReply\n1. Denied.\nDefence to Counterclaim\n2. It was paid.") == [
        ("1", "Denied."), ("2", "It was paid.")
    ]
    assert read("1. The label read\nCounterclaim\n2. It was wrong.")[0][1].endswith("Counterclaim")
    assert read("1. The parties agreed.\nCounterclaim\n2. It was wrong.")[0][1].endswith("Counterclaim")


def test_title_after_a_completed_lettered_list_requires_a_continuing_number_and_complete_words():
    prefix = "1. The tenant seeks:\n (a) damages; and\n (b) costs.\n"
    assert read(prefix + "The lease\n2. The tenant signed.") == [
        ("1", "The tenant seeks:\n(a) damages; and\n(b) costs."), ("2", "The tenant signed.")
    ]
    for extra in ("The tenant signed\n2. No.", "The lease\n90. No."):
        assert extra.split("\n")[0] in read(prefix + extra)[0][1]
    assert read("1. See also\n (b) costs.\nThe lease\n2. None.")[0][1].endswith("The lease")
    assert read(prefix.replace("costs.", "costs of") + "The lease\n2. None.")[0][1].endswith("The lease")
