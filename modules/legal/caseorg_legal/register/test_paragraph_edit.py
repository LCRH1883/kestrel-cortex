import pytest

from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_legal.register import paragraph_numbering as numbering
from caseorg_legal.register.models import ParagraphAnchor, ParagraphClaimLink, ResponseMatch
from caseorg_legal.register.tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

# ---- label numbering (pure) -------------------------------------------------------------------


def _items(rows):
    return [numbering.Item(id=i, part=part, level=lvl, kind=kind, label=label, pinned=pinned)
            for i, (part, lvl, kind, label, pinned) in enumerate(rows, start=1)]


def _labels(rows, styles=None, start=None):
    items = _items(rows)
    for pid, label in numbering.renumber(items, styles, start).items():
        items[pid - 1].label = label
    return [it.label for it in items]


def test_renumber_levels_restart_subs_and_return_to_main():
    rows = [("P1", 0, "paragraph", "x", False), ("P1", 0, "paragraph", "x", False),
            ("P1", 1, "paragraph", "x", False), ("P1", 1, "paragraph", "x", False),
            ("P1", 2, "paragraph", "x", False), ("P1", 2, "paragraph", "x", False),
            ("P1", 0, "paragraph", "x", False), ("P1", 1, "paragraph", "x", False)]
    assert _labels(rows) == ["1", "2", "2(a)", "2(b)", "2(b)(i)", "2(b)(ii)", "3", "3(a)"]


def test_renumber_counts_on_from_pinned_labels_and_skips_headings():
    rows = [("P1", 0, "paragraph", "7", False), ("P1", 0, "paragraph", "8A", True),
            ("P1", 0, "heading", "", False), ("P1", 0, "paragraph", "x", False),
            ("P1", 1, "paragraph", "9(c)", True), ("P1", 1, "paragraph", "x", False)]
    assert _labels(rows, start=("P1", 1)) == ["7", "8A", "", "9", "9(c)", "9(d)"]


def test_renumber_forward_only_keeps_earlier_printed_numbers():
    rows = [("P1", 0, "paragraph", "1", False), ("P1", 0, "paragraph", "~new", False),
            ("P1", 0, "paragraph", "10", False)]
    assert _labels(rows, start=("P1", 1)) == ["1", "2", "3"]
    garbled_first = [("P1", 0, "paragraph", "3", False), ("P1", 0, "paragraph", "~new", False)]
    assert _labels(garbled_first, start=("P1", 1)) == ["3", "4"]


def test_part_styles_and_continuing_parts():
    rows = [("A", 0, "paragraph", "x", False), ("A", 1, "paragraph", "x", False),
            ("A", 0, "paragraph", "x", False), ("B", 0, "paragraph", "x", False),
            ("B", 0, "paragraph", "x", False), ("C", 0, "paragraph", "x", False)]
    styles = {"A": {"main": "A", "sub": "(1)"}, "B": {"main": "I", "restart": False}, "C": {"main": "a"}}
    assert _labels(rows, styles) == ["A", "A(1)", "B", "III", "IV", "a"]


def test_guess_level_and_label_reads_printed_labels():
    assert numbering.guess_level_and_label("9. The Defendant", None)[:2] == (0, "9")
    assert numbering.guess_level_and_label("8A. Further,", None)[:2] == (0, "8A")
    assert numbering.guess_level_and_label("(c) costs", 1, "4(b)")[:2] == (1, "(c)")
    assert numbering.guess_level_and_label("(i) first", 1, "4(b)")[:2] == (2, "(i)")
    assert numbering.guess_level_and_label("(i) next letter", 1, "4(h)")[:2] == (1, "(i)")
    assert numbering.guess_level_and_label("2023 was a hard year", None)[0] is None
    assert numbering.counter_value("iv", "(i)") == 4 and numbering.format_counter(28, "A") == "AB"


# ---- API ----------------------------------------------------------------------------------------

PAGE_1 = """NOTICE OF CIVIL CLAIM
Part 1: STATEMENT OF FACTS
1. The Plaintiff lives in Vancouver.
The Defendant owns the building.
The parties signed a lease.
"""
PAGE_2 = """10. The repairs were late.
11. The Plaintiff gave notice.
"""


@pytest.fixture
def nocc(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings
    _item, ver = _make_evidence(api_user, p1, "CD-9301", "Notice of Civil Claim", area="court_documents")
    run = ExtractionRun.objects.create(version=ver, generation=1, profile="pdf-v1", status=ExtractionRun.Status.READY)
    for n, text in enumerate([PAGE_1, PAGE_2], start=1):
        SourceBlock.objects.create(run=run, order=n, page=n, origin="ocr", text=text, search_text=text.lower())
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "NOCC", "party_id": pp_a.id, "evidence_label": "CD-9301"},
        format="json",
    ).json()
    base = f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{fam['versions'][0]['id']}"
    assert api_client.post(f"{base}/paragraphs/detect").status_code == 201
    return base, p1, pp_b


def _rows(api_client, base):
    return api_client.get(f"{base}/paragraphs").json()["paragraphs"]


@pytest.mark.django_db
def test_detect_records_pages_and_printed_labels(api_client, nocc):
    base, *_ = nocc
    rows = _rows(api_client, base)
    assert [(r["label"], r["source_label"], r["page"]) for r in rows] == [("1", "1", 1), ("10", "10", 2), ("11", "11", 2)]
    assert rows[0]["page_verified"] and rows[0]["text"].startswith("The Plaintiff lives")


@pytest.mark.django_db
def test_split_renumbers_after_and_pages_follow_the_text(api_client, api_user, nocc):
    base, p1, pp_b = nocc
    first, ten = _rows(api_client, base)[:2]
    claim_link_para = ParagraphAnchor.objects.get(id=ten["id"])
    ResponseMatch.objects.create(source_paragraph=claim_link_para, responding_party=pp_b, stance="denies",
                                 reviewed_by=api_user)
    cut = first["text"].index("The Defendant")

    preview = api_client.post(f"{base}/paragraphs/{first['id']}/split", {"offsets": [cut], "dry_run": True},
                              format="json").json()
    assert preview["dry_run"] and preview["linked"] == 1
    assert [(c["old"], c["new"]) for c in preview["changes"]] == [("10", "3"), ("11", "4")]
    assert [r["label"] for r in _rows(api_client, base)] == ["1", "10", "11"], "a dry run saves nothing"

    res = api_client.post(f"{base}/paragraphs/{first['id']}/split", {"offsets": [cut]}, format="json")
    assert res.status_code == 201, res.content
    rows = res.json()["paragraphs"]
    assert [(r["label"], r["source_label"]) for r in rows] == [("1", "1"), ("2", ""), ("3", "10"), ("4", "11")]
    assert rows[1]["text"].startswith("The Defendant owns") and rows[1]["page"] == 1
    assert rows[2]["responses"], "responses stay on their paragraph when it is renumbered"


@pytest.mark.django_db
def test_insert_from_selection_goes_in_pdf_order_and_keeps_part(api_client, nocc):
    base, *_ = nocc
    res = api_client.post(
        f"{base}/paragraphs",
        {"text": "2. The Defendant owns the building.", "page": 1, "offset": PAGE_1.index("The Defendant"),
         "parse_label": True},
        format="json",
    )
    assert res.status_code == 201, res.content
    rows = res.json()["paragraphs"]
    assert [r["label"] for r in rows] == ["1", "2", "3", "4"]
    assert rows[1]["part"] == rows[0]["part"] == "Part 1: Statement of facts"
    assert rows[1]["source_label"] == "2" and rows[1]["text"] == "The Defendant owns the building."


@pytest.mark.django_db
@pytest.mark.parametrize("forget_offset", [False, True])
def test_insert_from_selection_lands_between_split_pieces(api_client, nocc, forget_offset):
    base, *_ = nocc
    first = _rows(api_client, base)[0]
    cuts = [first["text"].index("The Defendant"), first["text"].index("The parties")]
    rows = api_client.post(f"{base}/paragraphs/{first['id']}/split", {"offsets": cuts}, format="json").json()["paragraphs"]
    parties = ParagraphAnchor.objects.get(id=rows[2]["id"])
    # Near where it starts on the page (the parent's printed "1. " isn't in its text, so a few characters early).
    assert 0 <= PAGE_1.index("The parties") - parties.source_offset <= 3
    if forget_offset:  # older rows, or ones typed by hand, have no offset: they sit after the row before them
        ParagraphAnchor.objects.filter(id=parties.id).update(source_offset=None)
    api_client.delete(f"{base}/paragraphs/{rows[1]['id']}")

    res = api_client.post(
        f"{base}/paragraphs",
        {"text": "The Defendant owns the building.", "page": 1, "offset": PAGE_1.index("The Defendant")},
        format="json",
    )
    assert res.status_code == 201, res.content
    assert [r["text"][:18] for r in res.json()["paragraphs"]][:3] == [
        "The Plaintiff live", "The Defendant owns", "The parties signed",
    ]


@pytest.mark.django_db
def test_sub_paragraph_levels_and_pinned_label(api_client, nocc):
    base, *_ = nocc
    _one, ten, eleven = _rows(api_client, base)
    rows = api_client.patch(f"{base}/paragraphs/{eleven['id']}", {"level_delta": 1}, format="json").json()["paragraphs"]
    assert [r["label"] for r in rows] == ["1", "10", "10(a)"]
    bad = api_client.patch(f"{base}/paragraphs/{eleven['id']}", {"level_delta": 1}, format="json")
    assert bad.status_code == 400
    rows = api_client.patch(f"{base}/paragraphs/{ten['id']}", {"label": "8A"}, format="json").json()["paragraphs"]
    assert [(r["label"], r["label_pinned"]) for r in rows] == [("1", False), ("8A", True), ("8A(a)", False)]
    clash = api_client.patch(f"{base}/paragraphs/{eleven['id']}", {"level_delta": -1, "label": "1"}, format="json")
    assert clash.status_code == 400 and "already used" in clash.json()["detail"]


@pytest.mark.django_db
def test_delete_moves_links_to_paragraph_above_and_merge_joins_text(api_client, api_user, nocc):
    from caseorg_core.cases.models import ClaimIssue

    base, p1, pp_b = nocc
    one, ten, eleven = _rows(api_client, base)
    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A1", title="Late repairs")
    ParagraphClaimLink.objects.create(paragraph_id=ten["id"], claim=claim, created_by=api_user)
    rows = api_client.delete(f"{base}/paragraphs/{ten['id']}").json()["paragraphs"]
    assert [r["label"] for r in rows] == ["1", "2"]
    assert rows[0]["claims"][0]["local_id"] == "A1"

    rows = api_client.post(f"{base}/paragraphs/{eleven['id']}/merge", {"with": "previous"}, format="json").json()
    [merged] = rows["paragraphs"]
    assert merged["text"].endswith("The Plaintiff gave notice.") and (merged["page"], merged["page_end"]) == (1, 2)


@pytest.mark.django_db
def test_delete_skips_a_heading_when_moving_links(api_client, api_user, nocc):
    from caseorg_core.cases.models import ClaimIssue

    base, p1, _ = nocc
    one, ten, eleven = _rows(api_client, base)
    api_client.patch(f"{base}/paragraphs/{ten['id']}", {"kind": "heading"}, format="json")
    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A1", title="Late repairs")
    ParagraphClaimLink.objects.create(paragraph_id=eleven["id"], claim=claim, created_by=api_user)
    rows = api_client.delete(f"{base}/paragraphs/{eleven['id']}").json()["paragraphs"]
    assert [(r["kind"], r["claims"] and r["claims"][0]["local_id"]) for r in rows] == [
        ("paragraph", "A1"),
        ("heading", []),
    ]


@pytest.mark.django_db
def test_page_correction_is_kept_and_can_be_reset(api_client, nocc):
    base, *_ = nocc
    one = _rows(api_client, base)[0]
    assert api_client.patch(f"{base}/paragraphs/{one['id']}", {"page": 9}, format="json").status_code == 400
    row = api_client.patch(f"{base}/paragraphs/{one['id']}", {"page": 2}, format="json").json()["paragraphs"][0]
    assert (row["page"], row["page_manual"]) == (2, True)
    api_client.post(f"{base}/paragraphs/detect")
    assert _rows(api_client, base)[0]["page"] == 2, "finding paragraphs again leaves a hand-set page alone"
    row = api_client.patch(f"{base}/paragraphs/{one['id']}", {"page": None}, format="json").json()["paragraphs"][0]
    assert (row["page"], row["page_manual"]) == (1, False)


@pytest.mark.django_db
def test_part_style_and_move(api_client, nocc):
    base, *_ = nocc
    rows = _rows(api_client, base)
    part = rows[0]["part"]
    res = api_client.put(f"{base}/paragraph-styles", {"part": part, "main": "A"}, format="json").json()
    assert [r["label"] for r in res["paragraphs"]] == ["A", "B", "C"]
    assert res["paragraph_styles"][part]["main"] == "A"
    rows = api_client.post(f"{base}/paragraphs/{rows[2]['id']}/move", {"direction": "up"}, format="json").json()
    assert [r["text"][:14] for r in rows["paragraphs"]] == ["The Plaintiff ", "The Plaintiff ", "The repairs we"]
    assert [r["label"] for r in rows["paragraphs"]] == ["A", "B", "C"]


@pytest.mark.django_db
def test_pleading_versions_for_source_finds_the_pleading_using_a_file(api_client, nocc):
    base, p1, _ = nocc
    url = f"/api/proceedings/{p1.code}/documents/pleading-versions"
    [row] = api_client.get(url, {"label": "CD-9301", "version": 1}).json()
    assert row["display_label"] == "NOCC" and base.endswith(f"/{row['family_id']}/versions/{row['version_id']}")
    assert api_client.get(url, {"label": "CD-9301", "version": 2}).json() == []
    assert api_client.get(url, {"label": "CD-9301"}).status_code == 400
