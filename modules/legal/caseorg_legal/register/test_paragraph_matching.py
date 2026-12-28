"""Pleading paragraphs linked to claims and matched with responses and earlier versions."""

import pytest

from caseorg_core.cases.models import ClaimIssue, Position
from caseorg_legal.register.models import ParagraphClaimLink, ResponseMatch

from .tests import api_client, api_user, two_proceedings  # noqa: F401 - pytest fixtures


@pytest.mark.django_db
def test_pleading_paragraphs_link_to_claim_and_match_responses(api_client, two_proceedings):
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "nocc",
            "display_label": "Notice of Civil Claim",
            "party_id": pp_a.id,
            "meaningful_date": "2025-01-10",
            "date_kind": "filed",
            "is_paper_only": True,
        },
        format="json",
    ).json()
    ver_id = fam["versions"][0]["id"]

    # Add two paragraphs.
    p_a = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{ver_id}/paragraphs",
        {"part": "Part 1", "label": "¶4", "text": "The parties entered a written contract.", "page": 2},
        format="json",
    )
    assert p_a.status_code == 201
    p_b = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions/{ver_id}/paragraphs",
        {"part": "Part 1", "label": "¶5", "text": "The defendant failed to pay.", "page": 2},
        format="json",
    )
    assert p_b.status_code == 201
    para_ids = [p["id"] for p in p_b.json()["paragraphs"]]
    assert len(para_ids) == 2

    # Group both paragraphs into a new ClaimIssue.
    link_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/link-claim",
        {
            "paragraph_ids": para_ids,
            "new_claim_title": "Breach of written contract",
            "advanced_by_id": pp_a.id,
            "role": "material_fact",
        },
        format="json",
    )
    assert link_res.status_code == 201, link_res.content
    claim_local = link_res.json()["claim"]["local_id"]
    claim = ClaimIssue.objects.get(proceeding=p1, local_id=claim_local)

    # Match a multi-paragraph deemed denial from Bob (Rule 3-3(8)).
    match_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/match-response",
        {
            "source_paragraph_ids": para_ids,
            "responding_party_id": pp_b.id,
            "stance": "denies",
            "basis_kind": "deemed_rule",
            "rule_reference": "Rule 3-3(8)",
            "summary": "Deemed denied under Rule 3-3(8) where not expressly admitted.",
        },
        format="json",
    )
    assert match_res.status_code == 201, match_res.content
    assert len(match_res.json()["matches"]) == 2

    # Position on the linked ClaimIssue is synced automatically.
    pos = Position.objects.get(claim=claim, party=pp_b)
    assert pos.stance == Position.Stance.DENIES
    assert "Rule 3-3(8)" in pos.summary


@pytest.mark.django_db
def test_suggest_version_matches_read_only_claim_links_and_response_matches(
    api_client, two_proceedings
):
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings

    claim = ClaimIssue.objects.create(
        proceeding=p1,
        local_id="A1",
        title="Breach of steel supply contract",
        advanced_by=pp_a,
    )

    # Source pleading (NOCC)
    nocc = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Notice of Civil Claim", "party_id": pp_a.id},
        format="json",
    ).json()
    nocc_id = nocc["id"]
    nocc_v1_id = nocc["versions"][0]["id"]

    for lbl, txt in [
        ("1", "The plaintiff resides in Vancouver, British Columbia."),
        ("2", "The defendant operates a construction supply business."),
        ("3", "The defendant breached the steel supply contract by failing to deliver beams."),
    ]:
        r = api_client.post(
            f"/api/proceedings/{p1.code}/documents/{nocc_id}/versions/{nocc_v1_id}/paragraphs",
            {"part": "Part 1", "label": lbl, "text": txt},
            format="json",
        )
        assert r.status_code == 201

    nocc_paras = {
        p["label"]: p["id"]
        for p in api_client.get(
            f"/api/proceedings/{p1.code}/documents/{nocc_id}/versions/{nocc_v1_id}/paragraphs"
        ).json()["paragraphs"]
    }

    # Responding pleading (Response to Civil Claim)
    rcc = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "response_civil_claim",
            "display_label": "Response to Civil Claim",
            "party_id": pp_b.id,
            "related_family_id": nocc_id,
        },
        format="json",
    ).json()
    rcc_id = rcc["id"]
    rcc_v1_id = rcc["versions"][0]["id"]

    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{rcc_id}/versions/{rcc_v1_id}/paragraphs",
        {
            "part": "Division 1",
            "label": "1",
            "text": "The defendant admits paragraphs 1-2 of the Notice of Civil Claim.",
        },
        format="json",
    )
    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{rcc_id}/versions/{rcc_v1_id}/paragraphs",
        {
            "part": "Division 1",
            "label": "2",
            "text": "The defendant denies paragraph 3 regarding the breach of steel supply contract.",
        },
        format="json",
    )

    rcc_paras = {
        p["label"]: p["id"]
        for p in api_client.get(
            f"/api/proceedings/{p1.code}/documents/{rcc_id}/versions/{rcc_v1_id}/paragraphs"
        ).json()["paragraphs"]
    }

    links_before = ParagraphClaimLink.objects.count()
    matches_before = ResponseMatch.objects.count()

    res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{rcc_id}/versions/{rcc_v1_id}/suggest-matches",
        {},
        format="json",
    )
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["version_id"] == rcc_v1_id
    assert body["version_number"] == 1
    assert body["extraction_method"] == "local_rule_matcher"

    suggestions = body["suggestions"]
    claim_sugs = [s for s in suggestions if s["kind"] == "claim_link"]
    resp_sugs = [s for s in suggestions if s["kind"] == "response_match"]

    assert len(claim_sugs) >= 1
    c_sug = next(s for s in claim_sugs if s["claim_id"] == claim.id)
    assert c_sug["source_version_id"] == rcc_v1_id
    assert c_sug["source_paragraph_id"] == rcc_paras["2"]
    assert c_sug["claim_local_id"] == "A1"
    assert c_sug["extraction_method"] == "local_rule_matcher"

    admit_sug = next(s for s in resp_sugs if s["source_paragraph_id"] == rcc_paras["1"])
    assert admit_sug["target_family_id"] == nocc_id
    assert admit_sug["target_version_id"] == nocc_v1_id
    assert admit_sug["target_paragraph_ids"] == [nocc_paras["1"], nocc_paras["2"]]
    assert admit_sug["suggested_stance"] == "admits"

    deny_sug = next(s for s in resp_sugs if s["source_paragraph_id"] == rcc_paras["2"])
    assert deny_sug["target_paragraph_ids"] == [nocc_paras["3"]]
    assert deny_sug["suggested_stance"] == "denies"

    # Strictly read-only / non-destructive
    assert ParagraphClaimLink.objects.count() == links_before
    assert ResponseMatch.objects.count() == matches_before


@pytest.mark.parametrize("text, expected", [
    ("The defendant admits paragraph 1.", "admits"),
    ("The defendant denies paragraph 2.", "denies"),
    ("The defendant admits in part the allegation in paragraph 3.", "partly"),
    ("Paragraph 4 is outside the defendant’s knowledge.", "no_knowledge"),
    ("The defendant does not admit paragraph 5.", None),
    ("The defendant does not deny paragraph 5.", None),
    ("The defendant neither admits nor denies paragraph 5.", None),
    ("The defendant admits paragraph 1 and denies paragraph 2.", None),
    ("See paragraph 5 for the background.", None),
])
def test_only_an_express_unambiguous_position_can_be_prefilled(text, expected):
    from .match_suggestions import _infer_stance
    assert _infer_stance(text) == expected


def test_qualifying_part_and_printed_number_are_not_lost_in_a_list():
    from .paragraph_words import _para_refs
    text = "Paragraphs 1, 2(a)(i), and 4 – 6 of Part 2 are denied. See ¶¶ 3A & 1.2 in Part 1."
    assert _para_refs(text) == [("1", "2"), ("2(a)(i)", "2"), ("4-6", "2"), ("3A", "1"), ("1.2", "1")]
    assert _para_refs("See subparagraph 4 and paragraph 12345XYZ.") == []
    assert _para_refs("paragraphs 1-" + "9" * 5000) == [("1", None)]


def test_hangul_is_not_discarded_when_checking_if_two_allegations_are_the_same():
    from .paragraph_words import _content_tokens, _text_similarity
    assert {"물품을", "반환했다"} <= _content_tokens("피고가 물품을 반환했다")
    assert _text_similarity("원고가 400 상자를 보냈다", "피고는 400 달러를 받았다") < 0.75


@pytest.mark.django_db
def test_suggestions_use_only_live_words_and_targets(api_client, api_user, two_proceedings):
    from .models import ParagraphAnchor

    case, _, filer, respondent, _ = two_proceedings
    base = f"/api/proceedings/{case.code}/documents"
    notice = api_client.post(base, {"doc_type_code": "nocc", "party_id": filer.pk}, format="json").json()
    response = api_client.post(base, {
        "doc_type_code": "response_civil_claim", "party_id": respondent.pk, "related_family_id": notice["id"],
    }, format="json").json()

    def paragraph(family, label, text, removed):
        return ParagraphAnchor.objects.create(
            family_version_id=family["versions"][0]["id"], label=label, part="Part 1", text=text,
            created_by=api_user, marks={"manual": True, "struck": [[0, len(removed)]]} if removed else {},
        )

    paragraph(notice, "1", "Obsolete allegation.", "Obsolete allegation.")
    live = paragraph(notice, "2", "The goods arrived.", "")
    old = "The defendant admits paragraph 1 and A5."
    paragraph(response, "1", old + " The defendant denies paragraph 2 and A6.", old)
    paragraph(response, "2", "See paragraph 1.", "")
    ClaimIssue.objects.create(proceeding=case, local_id="A5", title="A different claim.")
    ClaimIssue.objects.create(proceeding=case, local_id="A6", title="Withdrawn matter.", status="withdrawn")
    version = response["versions"][0]["id"]
    url = f"{base}/{response['id']}/versions/{version}/suggest-matches"
    result = api_client.post(url, {}, format="json")
    assert result.status_code == 200, result.content
    suggestion, = result.json()["suggestions"]
    assert suggestion["target_paragraph_ids"] == [live.pk]
    assert suggestion["suggested_stance"] == "denies"
    assert suggestion["quoted_passage"] == "The defendant denies paragraph 2 and A6."
    assert not ResponseMatch.objects.exists()
