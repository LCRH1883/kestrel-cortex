import pytest

from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_legal.register.paragraph_detect import detect_paragraphs, without_struck_pages
from caseorg_legal.register.tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

# An amended pleading as its PDF text reads: old numbers and removed words sit beside the new ones.
PAGE = """Part 1: STATEMENT OF FACTS
5. This proceeding continues the claims started in Small Claims.
6.7. The transfer was opposed brought by the Defendants.
7. The Defendants gave no notice of it.
8. The Defendants relied on a report.
9. The report was added later.
"""


def spans(*words, skip=0):
    """Ranges of the given words in PAGE, each looked for after the one before."""
    out, pos = [], skip
    for word in words:
        at = PAGE.index(word, pos)
        out.append([at, at + len(word)])
        pos = at + len(word)
    return out


old_seven = PAGE.index("7. The Defendants gave")
MARKS = {1: {
    "struck": spans("6.", "opposed") + [[old_seven, old_seven + len("7. The Defendants gave no notice of it.")]],
    "underlined": spans("7.", "brought", "9. The report was added later."),
}}


def test_struck_numbers_and_removed_paragraphs_are_not_counted():
    found = detect_paragraphs([(1, PAGE)], MARKS)
    assert [p.label for p in found] == ["5", "7", "8", "9"]
    assert found[1].text.startswith("The transfer was opposed brought by the Defendants.")
    assert "7. The Defendants gave no notice of it." in found[1].text, "a removed paragraph stays, struck out, with the one before"


def test_what_a_paragraph_says_now_leaves_out_struck_words_for_readers_such_as_ai():
    seven = detect_paragraphs([(1, PAGE)], MARKS)[1]
    assert seven.said == "The transfer was brought by the Defendants."
    assert "opposed" in seven.text, "the printed text keeps every word"

    (_page, blanked), = without_struck_pages([(1, PAGE)], MARKS)
    assert len(blanked) == len(PAGE), "offsets into the page stay where they were"
    assert "opposed" not in blanked and "gave no notice" not in blanked and "brought by the Defendants" in blanked
    # Read from the blanked page alone, the numbering is still right.
    assert [p.label for p in detect_paragraphs([(1, blanked)])] == ["5", "7", "8", "9"]


@pytest.mark.parametrize("label, struck_label", [("1.", ""), ("2.1.", "2."), ("2. 1.", "2")])
def test_first_struck_word_is_kept_in_the_printed_body(label, struck_label):
    page = f"  {label} Old New terms.\n2. 대금 지급."
    start = page.index("Old")
    struck = [[start, start + 3]]
    if struck_label:
        struck.insert(0, [2, 2 + len(struck_label)])
    first, second = detect_paragraphs([(1, page)], {1: {"struck": struck}})
    assert (first.label, first.text, first.said) == ("1", "Old New terms.", "New terms.")
    assert (first.offset, second.offset) == (2, page.index("2. 대금"))


def test_a_removed_part_heading_does_not_change_the_live_part():
    page = "Part 1: Facts\n1. First.\nPart 2: Relief\n2. Second."
    marks = {1: {"struck": [[page.index("Part 2"), page.index("\n2.")]]}}
    first, second = detect_paragraphs([(1, page)], marks)
    assert first.said == "First." and "Part 2" in first.text
    assert first.part == second.part == "Part 1: Facts"


def test_number_and_marks_on_the_body_stay_separate_across_whitespace_and_korean():
    from caseorg_legal.register import paragraph_marks
    from caseorg_legal.register.models import ParagraphAnchor

    page = "1. 갑을병   30원\n미납."
    p = ParagraphAnchor(id=1, text="갑을병 30원\n미납.", page=1, source_offset=0)
    marks = {1: {"struck": [[3, 4], [5, 6], [9, 12], [13, 15]]}}
    p.marks = paragraph_marks.for_paragraphs([p], [(1, page)], marks)[p.id]
    assert [p.text[a:b] for a, b in p.marks["struck"]] == ["갑", "병 30원\n미납"]
    assert p.effective_text == "을\n."


@pytest.mark.django_db
def test_paragraph_list_shows_what_was_struck_out_and_added(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    _item, ver = _make_evidence(api_user, p1, "EV-9103", "Amended Notice of Civil Claim")
    run = ExtractionRun.objects.create(version=ver, generation=1, profile="pdf-v4", status=ExtractionRun.Status.READY)
    SourceBlock.objects.create(run=run, order=1, page=1, origin="embedded", text=PAGE, search_text=PAGE.lower(),
                               block_type="page", geometry={"marks": MARKS[1]})
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Amended NOCC", "party_id": pp_a.id, "evidence_label": "EV-9103",
         "meaningful_date": "2025-04-12", "date_kind": "filed", "status": "active"},
        format="json",
    ).json()
    url = f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{fam['versions'][0]['id']}/paragraphs"

    res = api_client.post(f"{url}/detect")
    assert res.status_code == 201, res.content
    rows = {p["label"]: p for p in api_client.get(url).json()["paragraphs"]}
    assert list(rows) == ["5", "7", "8", "9"]
    assert rows["5"]["marks"] is None and rows["8"]["marks"] is None

    seven, text = rows["7"]["marks"], rows["7"]["text"]
    assert [text[a:b] for a, b in seven["struck"]] == ["opposed", "7. The Defendants gave no notice of it."]
    assert [text[a:b] for a, b in seven["underlined"]] == ["brought"]
    assert seven["old_label"] == "6" and seven["label_added"] is True

    nine = rows["9"]["marks"]
    assert [rows["9"]["text"][a:b] for a, b in nine["underlined"]] == ["The report was added later."]
    assert nine["old_label"] == "" and nine["label_added"] is True
