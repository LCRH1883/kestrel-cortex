"""Court documents and their paragraphs in search."""

import pytest

from .tests import api_client, api_user, two_proceedings  # noqa: F401 - pytest fixtures


@pytest.mark.django_db
def test_scoped_search_case_documents_form_paragraphs_historical_and_isolation(
    api_client, api_user, two_proceedings
):
    from caseorg_core.search import service as search_service

    p1, p2, pp_a, _pp_b, _pp_c = two_proceedings

    # Form 33.01 in p1 and in p2 (to test strict proceeding scoping)
    f33_p1 = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "notice_hearing_application",
            "display_label": "Chambers Hearing Notice",
            "party_id": pp_a.id,
        },
        format="json",
    )
    assert f33_p1.status_code == 201, f33_p1.content
    f33_p1_id = f33_p1.json()["id"]

    f33_p2 = api_client.post(
        f"/api/proceedings/{p2.code}/documents",
        {
            "doc_type_code": "notice_hearing_application",
            "display_label": "Secret Case 2 Hearing Notice",
        },
        format="json",
    )
    assert f33_p2.status_code == 201, f33_p2.content
    f33_p2_id = f33_p2.json()["id"]

    # NOCC with v1 (superseded) and v2 (active), both containing Part 1 ¶8(b)
    nocc_p1 = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "nocc",
            "display_label": "Notice of Civil Claim",
            "party_id": pp_a.id,
            "meaningful_date": "2025-01-10",
            "date_kind": "filed",
        },
        format="json",
    ).json()
    nocc_id = nocc_p1["id"]
    v1_id = nocc_p1["versions"][0]["id"]

    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{nocc_id}/versions/{v1_id}/paragraphs",
        {"part": "Part 1", "label": "8(b)", "text": "Original defective foundation allegation."},
        format="json",
    )

    v2_body = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{nocc_id}/versions",
        {"role": "amended", "meaningful_date": "2025-03-10", "date_kind": "filed"},
        format="json",
    ).json()
    v2_id = next(v["id"] for v in v2_body["versions"] if v["version_number"] == 2)

    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{nocc_id}/versions/{v2_id}/paragraphs",
        {"part": "Part 1", "label": "8(b)", "text": "Amended defective foundation allegation with particulars."},
        format="json",
    )

    # Matching paragraph in p2 must never leak into p1 search
    nocc_p2 = api_client.post(
        f"/api/proceedings/{p2.code}/documents",
        {"doc_type_code": "nocc", "display_label": "Case 2 NOCC"},
        format="json",
    ).json()
    p2_v1_id = nocc_p2["versions"][0]["id"]
    api_client.post(
        f"/api/proceedings/{p2.code}/documents/{nocc_p2['id']}/versions/{p2_v1_id}/paragraphs",
        {"part": "Part 1", "label": "8(b)", "text": "Case 2 confidential foundation allegation."},
        format="json",
    )

    # Search Form 33.01 in p1
    form_hits = search_service.search(api_user, p1, "Form 33.01", kinds=["case_document"])["results"]
    assert any(h["url"] == f"/c/{p1.code}/documents/{f33_p1_id}" for h in form_hits)
    assert not any(str(f33_p2_id) in h["url"] or "Secret Case 2" in h["title"] for h in form_hits)

    # Search Part 1 ¶8(b) in p1
    para_hits = search_service.search(api_user, p1, "Part 1 ¶8(b)", kinds=["case_document"])["results"]
    assert len(para_hits) == 2
    assert all(h["url"] == f"/c/{p1.code}/documents/{nocc_id}" for h in para_hits)
    assert not any("Case 2" in h["title"] or "confidential" in h["snippet"] for h in para_hits)

    v1_hit = next(h for h in para_hits if h.get("version_number") == 1)
    v2_hit = next(h for h in para_hits if h.get("version_number") == 2)
    assert "[Historical]" in v1_hit["title"]
    assert "[Historical]" in v1_hit["label"]
    assert "[Historical]" not in v2_hit["title"]
