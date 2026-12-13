import pytest

from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_legal.register.models import ParagraphAnchor
from caseorg_legal.register.paragraph_detect import detect_paragraphs
from caseorg_legal.register.tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

PAGE_1 = """IN THE SUPREME COURT OF BRITISH COLUMBIA
NOTICE OF CIVIL CLAIM
If you intend to respond to this action, you or your lawyer must
(a) file a Response to Civil Claim in Form 2
"""
PAGE_2 = """- 2 -
CLAIM OF PLAINTIFF
Part 1: STATEMENT OF FACTS
1. The Plaintiff lives at 1168 Example Street, Vancouver.
2. The Defendant owns the building.
3. In 2023 the parties agreed that:
(a) repairs would finish by
14 March 2024; and
(b) costs would be shared.
71 . A stray number in a sentence is not a paragraph
"""
PAGE_3 = """4 . The Defendant did not finish the repairs.
Part 2: RELIEF SOUGHT
1. Damages.
2. Costs.
"""


def test_detect_paragraphs_parts_sequence_and_continuations():
    found = detect_paragraphs([(1, PAGE_1), (2, PAGE_2), (3, PAGE_3)])
    assert [(p.part, p.label, p.page) for p in found] == [
        ("Part 1: Statement of facts", "1", 2),
        ("Part 1: Statement of facts", "2", 2),
        ("Part 1: Statement of facts", "3", 2),
        ("Part 1: Statement of facts", "4", 3),
        ("Part 2: Relief sought", "1", 3),
        ("Part 2: Relief sought", "2", 3),
    ]
    third = found[2].text
    assert "(a) repairs would finish by\n14 March 2024; and" in third
    assert "71 . A stray number" in third, "out-of-sequence numbers stay in the running paragraph"
    assert "Form 2" not in " ".join(p.text for p in found), "front matter before paragraph 1 is skipped"


def test_detect_paragraphs_recovers_from_ocr_gaps_strips_page_footers_and_colon_typos():
    page_1 = """Part 1: STATEMENT OF FACTS
1. The Plaintiff is incorporated under the
Page 1 of 11
laws of British Columbia.
2: The Defendant carries on business in Vancouver.
The Plaintiff delivered notice.
10. The Plaintiff exercised its option right.
11. The option price was fixed under Schedule A.
"""
    found = detect_paragraphs([(1, page_1)])
    assert [(p.part, p.label) for p in found] == [
        ("Part 1: Statement of facts", "1"),
        ("Part 1: Statement of facts", "2"),
        ("Part 1: Statement of facts", "10"),
        ("Part 1: Statement of facts", "11"),
    ]
    assert "Page 1 of 11" not in found[0].text
    assert "laws of British Columbia." in found[0].text
    assert found[1].text.startswith("The Defendant carries on business")
    assert found[2].text.startswith("The Plaintiff exercised its option right.")
    assert found[3].text.startswith("The option price was fixed")


def test_detect_paragraphs_recovers_when_paragraph_1_is_ocr_garbled():
    page_1 = """Form 1 (Rule 3-1(1))
NOTICE OF CIVIL CLAIM
Part 1: STATEMENT OF FACTS
13 The Plaintiff is incorporated in British Columbia.
3. On March 1, 2024 the parties entered into a lease.
4, Under Section 4.1 the Plaintiff held an option.
8. The closing date was August 30, 2024.
9. The Plaintiff was ready to complete.
"""
    found = detect_paragraphs([(1, page_1)])
    assert [p.label for p in found] == ["3", "4", "8", "9"]


@pytest.mark.django_db
def test_detect_endpoint_stores_missing_paragraphs_once(api_client, api_user, two_proceedings):  # noqa: F811
    p1, p2, pp_a, _pp_b, _pp_c = two_proceedings
    _item, ver = _make_evidence(api_user, p1, "EV-9101", "Notice of Civil Claim")
    run = ExtractionRun.objects.create(version=ver, generation=1, profile="pdf-v1", status=ExtractionRun.Status.READY)
    for n, text in enumerate([PAGE_1, PAGE_2, PAGE_3], start=1):
        SourceBlock.objects.create(run=run, order=n, page=n, origin="embedded", text=text, search_text=text.lower())

    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "NOCC", "party_id": pp_a.id, "evidence_label": "EV-9101",
         "meaningful_date": "2025-04-12", "date_kind": "filed", "status": "active"},
        format="json",
    ).json()
    url = f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{fam['versions'][0]['id']}/paragraphs/detect"

    res = api_client.post(url)
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["created"] == 6 and body["skipped"] == 0
    assert [p["label"] for p in body["paragraphs"]] == ["1", "2", "3", "4", "1", "2"]
    assert body["paragraphs"][0]["page"] == 2

    again = api_client.post(url).json()
    assert again["created"] == 0 and again["skipped"] == 6
    assert ParagraphAnchor.objects.count() == 6

    # The same family id under another proceeding is not found.
    assert api_client.post(url.replace(f"/{p1.code}/", f"/{p2.code}/")).status_code == 404


@pytest.mark.django_db
def test_detect_endpoint_explains_missing_text(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    _make_evidence(api_user, p1, "EV-9102", "Scanned claim")
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Scan", "party_id": pp_a.id, "evidence_label": "EV-9102"},
        format="json",
    ).json()
    res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{fam['versions'][0]['id']}/paragraphs/detect"
    )
    assert res.status_code == 400
    assert "Run OCR" in res.json()["detail"]


def test_paragraph_references_handle_lists_ranges_and_parts():
    from caseorg_legal.register.services import _para_refs

    text = (
        "The facts alleged in paragraphs 1 and 2 of Part 1 of the notice of civil claim are admitted. "
        "Paragraphs 3, 4 and 6 to 8 are denied. See ¶ 9."
    )
    assert _para_refs(text) == [("1", "1"), ("2", "1"), ("3", None), ("4", None), ("6-8", None), ("9", None)]


@pytest.mark.django_db
def test_claim_brief_lists_linked_register_paragraphs(api_client, api_user, two_proceedings):  # noqa: F811
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_legal.register.models import ParagraphClaimLink

    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Synthetic NOCC", "party_id": pp_a.id},
        format="json",
    ).json()
    ver_id = fam["versions"][0]["id"]
    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{ver_id}/paragraphs",
        {"part": "Part 1", "label": "3", "text": "The Defendant did not finish the repairs."},
        format="json",
    )
    para = ParagraphAnchor.objects.get(label="3")
    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A9", title="Repairs not finished", advanced_by=pp_a)
    ParagraphClaimLink.objects.create(paragraph=para, claim=claim, created_by=api_user)

    brief = api_client.get(f"/api/proceedings/{p1.code}/claims/A9/brief").json()
    [row] = brief["register_pleaded"]
    assert (row["family_title"], row["part"], row["label"], row["is_current"]) == ("Synthetic NOCC", "Part 1", "3", True)
    rows = api_client.get(f"/api/proceedings/{p1.code}/claims").json()
    assert next(r for r in rows if r["local_id"] == "A9")["pleaded_at"] == "Synthetic NOCC ¶ 3"


@pytest.mark.django_db
def test_response_without_related_document_matches_one_claim_only(api_client, api_user, two_proceedings):  # noqa: F811
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings
    base = f"/api/proceedings/{p1.code}/documents"

    def family(code, label, party, date, paras):
        fam = api_client.post(
            base,
            {"doc_type_code": code, "display_label": label, "party_id": party.id, "meaningful_date": date,
             "date_kind": "filed"},
            format="json",
        ).json()
        ver = fam["versions"][0]["id"]
        for part, lbl, txt in paras:
            api_client.post(f"{base}/{fam['id']}/versions/{ver}/paragraphs", {"part": part, "label": lbl, "text": txt},
                            format="json")
        return fam["id"], ver

    claim_paras = [("Part 1: Statement of facts", "1", "The roof leaked."),
                   ("Part 1: Statement of facts", "2", "Repairs were late.")]
    old_id, old_ver = family("nocc", "Claim (first import)", pp_a, "2025-01-10", claim_paras)
    new_id, _ = family("nocc", "Claim (second import)", pp_a, "2025-02-10", claim_paras)
    resp_id, resp_ver = family(
        "response_civil_claim", "Response", pp_b, "2025-03-01",
        [("Part 1", "1", "The facts in paragraphs 1 and 2 of Part 1 are denied.")],
    )

    got = api_client.post(f"{base}/{resp_id}/versions/{resp_ver}/suggest-matches")
    assert got.status_code == 200, got.content
    matches = [s for s in got.json()["suggestions"] if s["kind"] == "response_match"]
    assert [m["target_family_id"] for m in matches] == [new_id]
    assert matches[0]["target_paragraph_labels"] == ["Part 1: Statement of facts ¶ 1", "Part 1: Statement of facts ¶ 2"]
    assert matches[0]["suggested_stance"] == "denies"

    # On a tie, the claim whose paragraphs carry allegations wins over the newer duplicate.
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_legal.register.models import ParagraphClaimLink

    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A7", title="Roof leaked", advanced_by=pp_a)
    para = ParagraphAnchor.objects.get(family_version_id=old_ver, label="1")
    ParagraphClaimLink.objects.create(paragraph=para, claim=claim, created_by=api_user)
    again = api_client.post(f"{base}/{resp_id}/versions/{resp_ver}/suggest-matches").json()["suggestions"]
    assert [m["target_family_id"] for m in again if m["kind"] == "response_match"] == [old_id]
