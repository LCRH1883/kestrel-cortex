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


def test_closing_parenthesis_numbering_is_distinct_from_an_embedded_list():
    pages = [(1, "STATEMENT OF DEFENCE\n1) The defendant admits service.\n\n2) The defendant denies payment."),
             (2, "3) The defendant asks for costs.")]
    assert [p.label for p in detect_paragraphs(pages)] == ["1", "2", "3"]
    first, second = detect_paragraphs([(1, "1. The terms were:\n1) cash;\n2) on delivery.\n2. Payment was due.")])
    assert first.said.endswith("1) cash;\n2) on delivery.")
    assert second.said == "Payment was due."


def test_detached_headings_between_paragraphs_are_not_allegations():
    pages = [(1, "Part 1: FACTS\n1. The buyer signed.\n\nPERFORMANCE\n\n2. Delivery failed.\nPage 1 of 2"),
             (2, "PARTICULARS OF THE DEFECTS\n\n3. The window was cracked.\n\nLOSS\n\n4. The cost was $50.")]
    found = detect_paragraphs(pages)
    assert [(p.label, p.said, p.page_end) for p in found] == [
        ("1", "The buyer signed.", 1), ("2", "Delivery failed.", 1),
        ("3", "The window was cracked.", 2), ("4", "The cost was $50.", 2),
    ]
    assert all(p.part == "Part 1: Facts" for p in found)
    one, two, _ = detect_paragraphs([(1, "1. Pay to:\n\nACME LIMITED\n\n2. The label read\nLOSS\n3. End.")])
    assert one.said.endswith("ACME LIMITED") and two.said.endswith("LOSS")


def test_an_unnumbered_section_with_restarted_numbers_keeps_its_own_locator():
    found = detect_paragraphs([(1, "1. A fact.\n2. A claim.\nRELIEF SOUGHT\n1. Damages.\n2. Costs.")])
    assert [(p.part, p.label) for p in found] == [("", "1"), ("", "2"), ("Relief sought", "1"), ("Relief sought", "2")]
    assert found[1].said == "A claim."


def test_ocr_punctuation_before_korean_text_and_part_numbers_in_a_sentence():
    pages = [(1, "Part 1: Facts\n1. The applicant used\nPart 123 of the catalogue.\n2: 피고는 동의하였다.\n3, 원고가 지급했다.")]
    found = detect_paragraphs(pages)
    assert [p.said for p in found] == ["The applicant used\nPart 123 of the catalogue.", "피고는 동의하였다.", "원고가 지급했다."]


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


AMENDED = """Part 1: STATEMENT OF FACTS
5. This proceeding continues the claims started in Small Claims.
6. On October 27, 2025, the Defendants started action S-
258101.
6.7. The transfer application was brought by the Defendants.
8. The Defendants relied on a report.
9. The Defendants presented that report as evidence.
7.10. The Defendants refused the demands until August
2026 to slow the Plaintiff down.
Part 2: RELIEF SOUGHT
1. Damages.
"""


def test_detect_paragraphs_reads_amended_numbers_printed_beside_struck_ones():
    found = detect_paragraphs([(1, AMENDED)])
    assert [p.label for p in found] == ["5", "6", "7", "8", "9", "10", "1"]
    assert found[1].text == "On October 27, 2025, the Defendants started action S-\n258101."
    assert found[2].text == "The transfer application was brought by the Defendants."
    assert found[5].text.endswith("2026 to slow the Plaintiff down.")


def test_detect_paragraphs_carries_on_after_a_missed_number_even_when_it_appears_later():
    # No Part headings were read, so the second Part's "3." used to block recovery after the lost "3.".
    text = """1. First fact.
2. Second fact.
3 Third fact, whose period was lost.
4. Fourth fact.
5. Fifth fact.
RELIEF SOUGHT
1. Damages.
2. Costs.
3. Interest.
4. Further relief.
5. Such other relief.
6. Anything else.
"""
    found = detect_paragraphs([(1, text)])
    assert [p.label for p in found] == ["1", "2", "4", "5", "1", "2", "3", "4", "5", "6"]


def test_detect_paragraphs_keeps_a_numbered_list_inside_its_paragraph():
    text = """Part 1: STATEMENT OF FACTS
1. The parties agreed.
2. The Plaintiff delivered the goods.
3. The Defendant accepted them.
4. The agreement had three terms:
1. payment on delivery;
2. delivery by March; and
3. no assignment.
5. The Defendant did not pay.
6. The Plaintiff gave notice.
"""
    found = detect_paragraphs([(1, text)])
    assert [p.label for p in found] == ["1", "2", "3", "4", "5", "6"]
    assert "1. payment on delivery;" in found[3].text and "3. no assignment." in found[3].text


@pytest.mark.django_db
@pytest.mark.parametrize("review", [{}, {"left_out": True}, {"marks": {"manual": True, "struck": [[1, 3]]}},
                                    {"corrected_text": "The reviewer corrected this."}])
def test_detect_endpoint_cuts_back_only_unreviewed_paragraphs(api_client, api_user, two_proceedings, review):  # noqa: F811
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    _item, ver = _make_evidence(api_user, p1, "EV-9102", "Amended Notice of Civil Claim")
    run = ExtractionRun.objects.create(version=ver, generation=1, profile="pdf-v1", status=ExtractionRun.Status.READY)
    SourceBlock.objects.create(run=run, order=1, page=1, origin="embedded", text=AMENDED, search_text=AMENDED.lower())
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Amended NOCC", "party_id": pp_a.id, "evidence_label": "EV-9102",
         "meaningful_date": "2025-04-12", "date_kind": "filed", "status": "active"},
        format="json",
    ).json()
    version_id = fam["versions"][0]["id"]
    part = "Part 1: Statement of facts"
    lumped = AMENDED.split("6. ", 1)[1].split("Part 2", 1)[0].strip()
    ParagraphAnchor.objects.create(family_version_id=version_id, part=part, label="5", source_label="5", order=1, created_by=api_user,
                                   text="This proceeding continues the claims started in Small Claims.", page=1)
    ParagraphAnchor.objects.create(family_version_id=version_id, part=part, label="6", source_label="6", order=2, created_by=api_user,
                                   text=lumped, page=1, **review)

    res = api_client.post(f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{version_id}/paragraphs/detect")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["created"] == 5 and body["trimmed"] == (0 if review else 1)
    assert [p["label"] for p in body["paragraphs"]] == ["5", "6", "7", "8", "9", "10", "1"]
    row = body["paragraphs"][1]
    assert row["text"] == (lumped if review else "On October 27, 2025, the Defendants started action S-\n258101.")
    if "marks" in review:
        assert row["marks"]["manual"] and row["marks"]["struck"] == [[1, 3]]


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
