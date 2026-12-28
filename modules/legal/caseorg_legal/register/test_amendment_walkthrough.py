"""One amendment from comparison through the review queue to the register on past dates."""

import pytest

from caseorg_legal.register.models import DocumentFamilyVersion, ParagraphClaimLink, ResponseMatch

from .tests import api_client, api_user, two_proceedings  # noqa: F401 - pytest fixtures


@pytest.mark.django_db
def test_walkthrough_amendment_comparison_review_queue_and_as_of_history(
    api_client, two_proceedings
):
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings

    # Step 1: Original NOCC (v1) filed 2025-01-10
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
    fam_id = fam["id"]
    v1_id = fam["versions"][0]["id"]

    # Add 4 paragraphs to v1
    v1_specs = [
        ("Part 1", "¶1", "The plaintiff is a resident of British Columbia.", 1),
        ("Part 1", "¶2", "The defendant operates a commercial construction business in Vancouver.", 1),
        (
            "Part 1",
            "¶3",
            "On May 1, 2024, the parties executed a written supply contract and the defendant failed to deliver the steel beams by June 1, 2024.",
            2,
        ),
        ("Part 1", "¶4", "The plaintiff also claims punitive damages for trespass to chattels.", 2),
    ]
    for part, label, text, page in v1_specs:
        r = api_client.post(
            f"/api/proceedings/{p1.code}/documents/{fam_id}/versions/{v1_id}/paragraphs",
            {"part": part, "label": label, "text": text, "page": page},
            format="json",
        )
        assert r.status_code == 201

    v1_paras = api_client.get(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/versions/{v1_id}/paragraphs"
    ).json()["paragraphs"]
    v1_by_label = {p["label"]: p["id"] for p in v1_paras}

    # Link v1 ¶2 and v1 ¶3 to separate claims
    link1 = api_client.post(
        f"/api/proceedings/{p1.code}/documents/link-claim",
        {
            "paragraph_ids": [v1_by_label["¶2"]],
            "new_claim_title": "Commercial operator status",
            "advanced_by_id": pp_a.id,
            "role": "background",
        },
        format="json",
    )
    assert link1.status_code == 201
    link2 = api_client.post(
        f"/api/proceedings/{p1.code}/documents/link-claim",
        {
            "paragraph_ids": [v1_by_label["¶3"]],
            "new_claim_title": "Breach of supply contract",
            "advanced_by_id": pp_a.id,
            "role": "material_fact",
        },
        format="json",
    )
    assert link2.status_code == 201

    # Walkthrough Step 5 setup: Bob already responded to v1 ¶3
    resp_match = api_client.post(
        f"/api/proceedings/{p1.code}/documents/match-response",
        {
            "source_paragraph_ids": [v1_by_label["¶3"]],
            "responding_party_id": pp_b.id,
            "stance": "denies",
            "basis_kind": "express",
            "summary": "Defendant denies breaching the supply contract.",
        },
        format="json",
    )
    assert resp_match.status_code == 201

    # Walkthrough Step 4: Add proposed Amended NOCC (v2) dated 2025-04-12 — must stay proposed!
    v2_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/versions",
        {
            "role": "proposed",
            "meaningful_date": "2025-04-12",
            "date_kind": "filed",
            "summary": "Proposed Amended NOCC",
        },
        format="json",
    )
    assert v2_res.status_code == 201, v2_res.content
    v2_ver = next(v for v in v2_res.json()["versions"] if v["version_number"] == 2)
    v1_ver = next(v for v in v2_res.json()["versions"] if v["version_number"] == 1)
    assert v2_ver["status"] == "proposed"
    assert v2_ver["is_current"] is False
    assert v1_ver["status"] == "active"
    assert v1_ver["is_current"] is True
    v2_id = v2_ver["id"]

    # Add paragraphs to v2: unchanged, added, renumbered, split (2 pieces); v1 ¶4 removed
    v2_specs = [
        ("Part 1", "¶1", "The plaintiff is a resident of British Columbia.", 1),
        ("Part 1", "¶2", "The parties exchanged preliminary tender correspondence in April 2024.", 1),
        ("Part 1", "¶3", "The defendant operates a commercial construction business in Vancouver.", 1),
        ("Part 1", "¶4", "On May 1, 2024, the parties executed a written supply contract.", 2),
        ("Part 1", "¶5", "The defendant failed to deliver the steel beams by June 1, 2024.", 2),
    ]
    for part, label, text, page in v2_specs:
        r = api_client.post(
            f"/api/proceedings/{p1.code}/documents/{fam_id}/versions/{v2_id}/paragraphs",
            {"part": part, "label": label, "text": text, "page": page},
            format="json",
        )
        assert r.status_code == 201

    # Compare v1 -> v2
    cmp_res = api_client.get(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/compare?from_version_id={v1_id}&to_version_id={v2_id}"
    )
    assert cmp_res.status_code == 200, cmp_res.content
    cmp_body = cmp_res.json()
    assert cmp_body["family_id"] == fam_id
    mappings = cmp_body["mappings"]

    kinds_by_pair = {
        (
            m["old_paragraph"]["paragraph_number"] if m["old_paragraph"] else None,
            m["new_paragraph"]["paragraph_number"] if m["new_paragraph"] else None,
        ): m["kind"]
        for m in mappings
    }
    assert kinds_by_pair[("¶1", "¶1")] == "unchanged"
    assert kinds_by_pair[("¶2", "¶3")] == "renumbered"
    assert kinds_by_pair[("¶3", "¶4")] == "split"
    assert kinds_by_pair[("¶3", "¶5")] == "split"
    assert kinds_by_pair[("¶4", None)] == "removed"
    assert kinds_by_pair[(None, "¶2")] == "added"

    # Verify serialized paragraph metadata
    split_m = next(m for m in mappings if m["kind"] == "split")
    assert split_m["old_paragraph"]["page_label"] == "p. 2"
    assert split_m["old_paragraph"]["response_count"] == 1
    assert len(split_m["old_paragraph"]["claim_links"]) == 1

    # Confirm comparison and activate v2
    confirm_payload = {
        "from_version_id": v1_id,
        "to_version_id": v2_id,
        "activate_version": True,
        "mappings": [
            {
                "id": m["id"],
                "old_paragraph_id": m["old_paragraph_id"],
                "new_paragraph_id": m["new_paragraph_id"],
                "kind": m["kind"],
                "carry_links": m["carry_links"],
                "summary": m["summary"],
            }
            for m in mappings
        ],
    }
    conf_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/compare/confirm",
        confirm_payload,
        format="json",
    )
    assert conf_res.status_code == 200, conf_res.content
    conf_body = conf_res.json()
    assert all(m["status"] == "confirmed" for m in conf_body["mappings"])

    # v2 is now active, v1 is superseded
    v1_db = DocumentFamilyVersion.objects.get(id=v1_id)
    v2_db = DocumentFamilyVersion.objects.get(id=v2_id)
    assert v1_db.status == DocumentFamilyVersion.Status.SUPERSEDED
    assert v1_db.is_current is False
    assert v2_db.status == DocumentFamilyVersion.Status.ACTIVE
    assert v2_db.is_current is True

    # Renumbered ¶2 -> ¶3 carried its claim link; historical links & responses on v1 remain intact
    v2_paras = api_client.get(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/versions/{v2_id}/paragraphs"
    ).json()["paragraphs"]
    v2_by_label = {p["label"]: p["id"] for p in v2_paras}
    assert ParagraphClaimLink.objects.filter(paragraph_id=v2_by_label["¶3"]).count() == 1
    assert ParagraphClaimLink.objects.filter(paragraph_id=v1_by_label["¶2"]).count() == 1
    assert ParagraphClaimLink.objects.filter(paragraph_id=v1_by_label["¶3"]).count() == 1
    assert ResponseMatch.objects.filter(source_paragraph_id=v1_by_label["¶3"]).count() == 1
    # Split (carry_links=False) did NOT auto-carry links onto v2 ¶4 or ¶5
    assert ParagraphClaimLink.objects.filter(paragraph_id=v2_by_label["¶4"]).count() == 0

    # Review queue has allegation items (split x2, removed, added) AND response items (for v1 ¶3 split)
    rq_res = api_client.get(f"/api/proceedings/{p1.code}/review-queue")
    assert rq_res.status_code == 200
    rq = rq_res.json()
    categories = [i["category"] for i in rq["items"]]
    assert "allegation" in categories
    assert "response" in categories
    resp_items = [i for i in rq["items"] if i["category"] == "response"]
    assert any("Rule 6-1(5)-(7)" in i["detail"] for i in resp_items)
    initial_open = rq["counts"]["open"]
    assert initial_open == len(rq["items"])

    # Register list exposes open_review_count
    reg_now = api_client.get(f"/api/proceedings/{p1.code}/documents").json()
    assert reg_now["open_review_count"] == initial_open

    # Resolve a response review item
    target_item = resp_items[0]
    res_resolve = api_client.post(
        f"/api/proceedings/{p1.code}/review-queue/{target_item['id']}/resolve",
        {"status": "confirmed", "resolution_note": "Reviewed under Rule 6-1(5); amended response requested."},
        format="json",
    )
    assert res_resolve.status_code == 200, res_resolve.content
    resolved = res_resolve.json()
    assert resolved["status"] == "confirmed"
    assert resolved["resolved_by"] == "regtest"
    assert resolved["resolved_at"] is not None

    reg_after = api_client.get(f"/api/proceedings/{p1.code}/documents").json()
    assert reg_after["open_review_count"] == initial_open - 1

    # Add a proposed v3 dated 2025-05-01 — must be excluded from as_of historical queries
    api_client.post(
        f"/api/proceedings/{p1.code}/documents/{fam_id}/versions",
        {
            "role": "proposed",
            "meaningful_date": "2025-05-01",
            "date_kind": "filed",
            "summary": "Proposed Further Amended NOCC",
        },
        format="json",
    )

    # As-of before original filing: family omitted
    before_res = api_client.get(f"/api/proceedings/{p1.code}/documents?as_of=2025-01-01").json()
    assert before_res["as_of"] == "2025-01-01"
    assert before_res["items"] == []

    # As-of between v1 and v2: returns v1
    mid_res = api_client.get(f"/api/proceedings/{p1.code}/documents?as_of=2025-02-01").json()
    assert mid_res["as_of"] == "2025-02-01"
    assert len(mid_res["items"]) == 1
    assert mid_res["items"][0]["current_version"]["id"] == v1_id
    assert mid_res["items"][0]["display_version"]["id"] == v1_id

    # As-of on/after v2 (even after proposed v3): returns v2
    after_res = api_client.get(f"/api/proceedings/{p1.code}/documents?as_of=2025-06-01").json()
    assert after_res["as_of"] == "2025-06-01"
    assert len(after_res["items"]) == 1
    assert after_res["items"][0]["current_version"]["id"] == v2_id
    assert after_res["items"][0]["display_version"]["id"] == v2_id
