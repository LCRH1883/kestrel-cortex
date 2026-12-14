import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Position, Proceeding, ProceedingParty
from caseorg_core.cases.parties import role_group
from caseorg_core.documents.models import (
    Acquisition,
    Blob,
    DocumentVersion,
    EvidenceItem,
    FamilyLink,
    UseGrant,
)
from caseorg_core.sync.registry import unclassified
from caseorg_legal.register.models import (
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphClaimLink,
    ParagraphMapping,
    ResponseMatch,
    ReviewQueueItem,
)

COURT = "court_documents"


@pytest.fixture
def api_user(db):
    return get_user_model().objects.create_user(username="regtest", password="pw")


@pytest.fixture
def api_client(api_user):
    client = APIClient()
    client.force_authenticate(user=api_user)
    return client


@pytest.fixture
def two_proceedings(db):
    p1 = Proceeding.objects.create(code="R1", court="BCSC", court_file_number="S-000009", title="Register Action 1")
    p2 = Proceeding.objects.create(code="R2", court="BCSC", court_file_number="S-000010", title="Other Action 2")
    alice = Party.objects.create(name="Alice Plaintiff", short_name="Alice")
    bob = Party.objects.create(name="Bob Defendant", short_name="Bob")
    carol = Party.objects.create(name="Carol Defendant", short_name="Carol")
    pp_a = ProceedingParty.objects.create(proceeding=p1, party=alice, role=ProceedingParty.Role.PLAINTIFF)
    pp_b = ProceedingParty.objects.create(proceeding=p1, party=bob, role=ProceedingParty.Role.DEFENDANT)
    pp_c = ProceedingParty.objects.create(proceeding=p1, party=carol, role=ProceedingParty.Role.DEFENDANT)
    return p1, p2, pp_a, pp_b, pp_c


def _make_evidence(user, proceeding: Proceeding, label: str, title: str, kind: str = "pdf", area: str = ""):
    """A stored file in ``proceeding``: evidence by default; ``area="court_documents"`` for a court file."""
    blob, _ = Blob.objects.get_or_create(
        sha256=f"{label:<64}"[:64].replace(" ", "0"),
        defaults={"size": 128, "media_type": "application/pdf", "relative_path": f"test/{label}.pdf"},
    )
    item = EvidenceItem.objects.create(label=label, title=title, created_by=user, area=area)
    ver = DocumentVersion.objects.create(
        evidence_item=item,
        number=1,
        blob=blob,
        kind=kind,
        original_name=f"{label}.pdf",
        created_by=user,
    )
    acq = Acquisition.objects.create(
        evidence_item=item,
        blob=blob,
        original_filename=f"{label}.pdf",
        method=Acquisition.Method.FILED,
        origin_proceeding=proceeding,
        request_id=f"req-{label}",
        created_by=user,
    )
    UseGrant.objects.create(
        acquisition=acq,
        proceeding=proceeding,
        status=UseGrant.Status.APPROVED,
        reviewed_by=user,
    )
    return item, ver


@pytest.mark.django_db
def test_catalogue_distinguishes_33_01_and_33_1_and_searches_aliases(api_client):
    res = api_client.get("/api/document-types")
    assert res.status_code == 200
    rows = res.json()
    by_form = {r["form_number"]: r for r in rows if r["form_number"]}
    assert by_form["33.01"]["code"] == "notice_hearing_application"
    assert by_form["33.1"]["code"] == "order_signing_instructions"
    assert any(r["code"] == "other_unclassified" for r in rows)

    alias_res = api_client.get("/api/document-types?q=NOCC")
    assert alias_res.status_code == 200
    assert any(r["code"] == "nocc" for r in alias_res.json())


@pytest.mark.django_db
def test_register_correspondence_attachment_preserves_provenance_and_court_timeline(
    api_client, api_user, two_proceedings
):
    p1, _p2, pp_a, pp_b, pp_c = two_proceedings
    email_item, email_ver = _make_evidence(api_user, p1, "EV-9001", "Email serving Amended NOCC", kind="email")
    att_item, att_ver = _make_evidence(api_user, p1, "EV-9002", "Amended_NOCC.pdf", kind="pdf")
    FamilyLink.objects.create(
        parent_version=email_ver,
        child_item=att_item,
        child_version=att_ver,
        role=FamilyLink.Role.ATTACHMENT,
        locator="1.2",
        filename="Amended_NOCC.pdf",
    )

    # Register attachment without explicitly naming parent correspondence: service auto-detects FamilyLink.
    create_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "nocc",
            "display_label": "Amended Notice of Civil Claim",
            "party_id": pp_a.id,
            "evidence_label": att_item.label,
            "meaningful_date": "2025-04-12",
            "date_kind": "filed",
            "status": "active",
        },
        format="json",
    )
    assert create_res.status_code == 201, create_res.content
    family = create_res.json()
    assert family["versions"][0]["source_correspondence"]["label"] == email_item.label

    # Also register an undated paper-only document: must remain undated (never upload timestamp).
    undated_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "other_unclassified",
            "display_label": "Mystery Registry Envelope",
            "is_paper_only": True,
        },
        format="json",
    )
    assert undated_res.status_code == 201
    assert undated_res.json()["versions"][0]["meaningful_date"] is None
    assert undated_res.json()["versions"][0]["date_kind"] == "unknown"

    # Record multi-recipient service event on the Amended NOCC.
    srv_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents/{family['id']}/events",
        {
            "event_kind": "served",
            "actor_id": pp_a.id,
            "event_date": "2025-04-14",
            "source_correspondence_label": email_item.label,
            "title": "Served Amended NOCC on Defendants",
            "recipients": [
                {"party_id": pp_b.id, "method": "email", "served_on": "2025-04-14", "acknowledged": True},
                {"party_id": pp_c.id, "method": "personal", "served_on": "2025-04-16", "acknowledged": False},
            ],
        },
        format="json",
    )
    assert srv_res.status_code == 201, srv_res.content
    assert len(srv_res.json()["events"]) >= 2

    # Register listing counts dated & undated accurately and detects correspondence shortcut.
    list_res = api_client.get(f"/api/proceedings/{p1.code}/documents")
    assert list_res.status_code == 200
    body = list_res.json()
    assert body["dated_count"] == 1
    assert body["undated_count"] == 1
    assert body["shortcuts"]["correspondence"] == 1

    # Court process timeline includes both filing and multi-recipient service in chronological order.
    tl_res = api_client.get(f"/api/proceedings/{p1.code}/court-timeline")
    assert tl_res.status_code == 200
    tl = tl_res.json()
    dates = [e["event_date"] for e in tl["items"] if e["event_date"]]
    assert dates == sorted(dates)
    served_events = [e for e in tl["items"] if e["event_kind"] == "served"]
    assert len(served_events) == 1
    assert len(served_events[0]["recipients"]) == 2
    assert served_events[0]["source_correspondence"]["label"] == email_item.label


@pytest.mark.django_db
def test_scope_isolation_blocks_other_proceeding_evidence(api_client, api_user, two_proceedings):
    p1, p2, pp_a, _pp_b, _pp_c = two_proceedings
    foreign_item, _ = _make_evidence(api_user, p2, "EV-9099", "Secret P2 Filing")

    res = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": "nocc",
            "display_label": "Foreign P2 Filing",
            "party_id": pp_a.id,
            "evidence_label": foreign_item.label,
        },
        format="json",
    )
    assert res.status_code in (400, 404)
    assert not DocumentFamily.objects.filter(proceeding=p1).exists()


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
        {"status": "relinked", "resolution_note": "Reviewed under Rule 6-1(5); amended response requested."},
        format="json",
    )
    assert res_resolve.status_code == 200, res_resolve.content
    resolved = res_resolve.json()
    assert resolved["status"] == "relinked"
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


@pytest.mark.django_db
def test_sync_registry_has_no_unclassified_models():
    assert unclassified() == []
    assert ParagraphMapping._meta.label == "register.ParagraphMapping"
    assert ReviewQueueItem._meta.label == "register.ReviewQueueItem"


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


@pytest.mark.django_db
def test_create_custom_document_type_and_register_document(api_client, two_proceedings):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings

    # Validation checks
    bad_name = api_client.post(
        "/api/document-types",
        {"name": "   ", "doc_class": "evidence"},
        format="json",
    )
    assert bad_name.status_code == 400

    bad_class = api_client.post(
        "/api/document-types",
        {"name": "Custom Form", "doc_class": "nonexistent_class"},
        format="json",
    )
    assert bad_class.status_code == 400

    # Create custom document type (code omitted -> auto-slugified)
    create_res = api_client.post(
        "/api/document-types",
        {
            "name": "Notice of Expert Report",
            "doc_class": "evidence",
            "form_number": "99.1",
            "rule_reference": "Rule 11-6",
            "aliases": ["Expert Notice", "Rule 11-6 Notice"],
        },
        format="json",
    )
    assert create_res.status_code == 201, create_res.content
    dt = create_res.json()
    assert dt["code"] == "notice_of_expert_report"
    assert dt["home_class"] == 3
    assert dt["doc_class"] == "evidence"
    assert dt["form_number"] == "99.1"
    assert dt["default_route"] == "Rule 11-6"
    assert dt["aliases"] == ["Expert Notice", "Rule 11-6 Notice"]
    assert dt["is_custom"] is True

    # Register a document using the new custom document type
    fam_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": dt["code"],
            "display_label": "Plaintiff's Structural Engineering Expert Notice",
            "party_id": pp_a.id,
        },
        format="json",
    )
    assert fam_res.status_code == 201, fam_res.content
    assert fam_res.json()["doc_type"]["code"] == dt["code"]


@pytest.mark.django_db
def test_document_filers_keep_whole_sides_and_named_subsets_distinct(api_client, two_proceedings):
    case, other, plaintiff, bob, carol = two_proceedings
    for party in (bob, carol):
        party.side = ProceedingParty.Side.OPPOSING
        party.save(update_fields=["side"])
    defendants = role_group(case, ProceedingParty.Role.DEFENDANT)
    other_plaintiffs = role_group(other, ProceedingParty.Role.PLAINTIFF)
    base = f"/api/proceedings/{case.code}/documents"
    timeline = f"/api/proceedings/{case.code}/court-timeline"

    def file_document(label, **selection):
        response = api_client.post(base, {
            "display_label": label, "doc_type_code": "response_civil_claim", "meaningful_date": "2026-01-02", **selection,
        }, format="json")
        assert response.status_code == 201, response.content
        return response.json()

    joint = file_document("Joint filing", party_ids=[bob.id, carol.id, bob.id], group_ids=[])
    collective = file_document("Collective filing", party_ids=[], group_ids=[defendants.id])
    single = file_document("Original single-party filing", party_id=plaintiff.id)
    assert joint["filed_by"] == collective["filed_by"] == "other"
    assert {p["id"] for p in joint["filers"]["parties"]} == {bob.id, carol.id}
    assert joint["party"] is None
    assert joint["filers"]["groups"] == []
    assert joint["events"][0]["actor_label"] == "Bob, Carol"
    assert [g["id"] for g in collective["filers"]["groups"]] == [defendants.id]
    assert single["filers"]["parties"] == [single["party"]]

    def register_ids(query):
        response = api_client.get(f"{base}?auto_sync=0&{query}")
        return {row["id"] for row in response.json()["items"]}

    assert register_ids(f"party={bob.id}") == {joint["id"], collective["id"]}
    assert register_ids(f"party_group={defendants.id}") == {joint["id"], collective["id"]}
    assert register_ids(f"party={bob.id}&party={plaintiff.id}") == {joint["id"], collective["id"], single["id"]}
    assert register_ids("q=Carol") == {joint["id"]}
    events = api_client.get(f"{timeline}?auto_sync=0&party_group={defendants.id}").json()["items"]
    assert {row["family_id"] for row in events} == {joint["id"], collective["id"]}

    later = ProceedingParty.objects.create(
        proceeding=case, party=Party.objects.create(name="Later Defendant"), role=ProceedingParty.Role.DEFENDANT,
    )
    assert register_ids(f"party={later.id}") == {collective["id"]}

    detail = f"{base}/{joint['id']}"
    rejected = api_client.patch(detail, {"party_ids": [plaintiff.id], "group_ids": [other_plaintiffs.id]}, format="json")
    assert rejected.status_code == 400
    assert api_client.get(detail).json()["filers"] == joint["filers"]
    update = api_client.patch(detail, {"party_ids": [plaintiff.id], "group_ids": [defendants.id]}, format="json")
    assert update.status_code == 200
    assert [p["id"] for p in update.json()["filers"]["parties"]] == [plaintiff.id]
    assert [g["id"] for g in update.json()["filers"]["groups"]] == [defendants.id]
    old_client = api_client.patch(detail, {"party_id": bob.id}, format="json")
    assert old_client.json()["filers"] == {"parties": [old_client.json()["party"]], "groups": []}
    clear = api_client.patch(detail, {"party_ids": [], "group_ids": []}, format="json")
    assert clear.json()["filers"] == {"parties": [], "groups": []}



@pytest.mark.django_db
def test_register_write_flows_label_fallback_dates_status_as_of_and_search(
    api_client, api_user, two_proceedings
):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    base = f"/api/proceedings/{p1.code}/documents"
    _make_evidence(api_user, p1, "EV-7001", "Original synthetic claim", area=COURT)
    _make_evidence(api_user, p1, "EV-7002", "Amended synthetic claim", area=COURT)
    _make_evidence(api_user, p1, "EV-7003", "Stamped synthetic copy", area=COURT)

    # Paper-only with no working label falls back to the official title, then the type name.
    res = api_client.post(base, {"doc_type_code": "nocc", "official_title": "Official NOCC"}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["display_label"] == "Official NOCC"
    res = api_client.post(base, {"doc_type_code": "nocc", "is_paper_only": True}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["display_label"] == DocumentFamily.objects.get(id=res.json()["id"]).doc_type.name

    # A date kind without a date is stored as "unknown" (no "Filed" on an undated version).
    res = api_client.post(
        base,
        {"doc_type_code": "nocc", "display_label": "Undated", "date_kind": "filed", "meaningful_date": None},
        format="json",
    )
    assert res.json()["versions"][0]["date_kind"] == "unknown"

    # Invalid status is rejected rather than stored.
    bad = api_client.post(base, {"doc_type_code": "nocc", "display_label": "X", "status": "bogus"}, format="json")
    assert bad.status_code == 400

    fam = api_client.post(
        base,
        {
            "doc_type_code": "nocc",
            "display_label": "Synthetic NOCC",
            "party_id": pp_a.id,
            "evidence_label": "EV-7001",
            "meaningful_date": "2025-01-10",
            "date_kind": "filed",
        },
        format="json",
    ).json()
    vurl = f"{base}/{fam['id']}/versions"
    assert api_client.post(
        vurl,
        {"role": "amended", "evidence_label": "EV-7002", "meaningful_date": "2025-03-01", "date_kind": "filed"},
        format="json",
    ).status_code == 201
    # A later-dated stamped copy must not displace the amended version as of a later date.
    assert api_client.post(
        vurl,
        {
            "role": "stamped_copy",
            "evidence_label": "EV-7003",
            "meaningful_date": "2025-03-05",
            "date_kind": "filed",
            "make_current": False,
        },
        format="json",
    ).status_code == 201
    # An explicit non-default status choice (draft) is honoured on a paper supplement.
    detail = api_client.post(
        vurl, {"role": "supplement", "status": "draft", "make_current": False}, format="json"
    ).json()
    supplement = next(v for v in detail["versions"] if v["role"] == "supplement")
    assert supplement["status"] == "draft"
    assert supplement["date_kind"] == "unknown"

    rows = api_client.get(f"{base}?as_of=2025-03-10&auto_sync=0").json()["items"]
    row = next(r for r in rows if r["id"] == fam["id"])

    assert row["current_version"]["evidence"]["label"] == "EV-7002"  # a court file is used as it is

    # Search finds the family by an EV-label of an earlier (non-current) version.
    found = api_client.get(f"{base}?q=EV-7001&auto_sync=0").json()["items"]
    assert [r["id"] for r in found] == [fam["id"]]

    # A court-timeline event linked to a document and a claim is filterable by that claim.
    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A9", title="Synthetic claim", advanced_by=pp_a)
    ev = api_client.post(
        f"/api/proceedings/{p1.code}/court-timeline",
        {"event_kind": "heard", "event_date": "2025-04-01", "family_id": fam["id"], "claim_local_id": "A9"},
        format="json",
    )
    assert ev.status_code == 201, ev.content
    tl = api_client.get(f"/api/proceedings/{p1.code}/court-timeline?claim=A9&auto_sync=0").json()["items"]
    assert [i["id"] for i in tl] == [ev.json()["id"]]
    assert tl[0]["family_id"] == fam["id"] and tl[0]["claim"]["id"] == claim.id


@pytest.mark.django_db
def test_amended_title_wording():
    from .services import amended_title

    assert amended_title("Response to Civil Claim") == "Amended Response to Civil Claim"
    assert amended_title("Amended Response to Civil Claim") == "Further Amended Response to Civil Claim"
    assert amended_title("Further Amended Notice") == "Further Amended Notice"


@pytest.mark.django_db
def test_current_amended_version_retitles_the_document(api_client, two_proceedings):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "response_civil_claim", "display_label": "Response to Civil Claim",
         "official_title": "Response to Civil Claim", "party_id": pp_a.id},
        format="json",
    ).json()
    url = f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions"

    # A proposed draft never renames the document.
    draft = api_client.post(url, {"role": "proposed", "display_label": "Amended Response to Civil Claim"}, format="json")
    assert draft.status_code == 201, draft.content
    assert draft.json()["display_label"] == "Response to Civil Claim"

    res = api_client.post(url, {"role": "amended", "display_label": "Amended Response to Civil Claim"}, format="json")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["display_label"] == "Amended Response to Civil Claim"
    assert body["official_title"] == "Amended Response to Civil Claim"

    # The user may choose a different title.
    res = api_client.post(url, {"role": "amended", "display_label": "Response (second amendment)"}, format="json")
    assert res.json()["display_label"] == "Response (second amendment)"


@pytest.mark.django_db
def test_edit_version_details_and_service_events(api_client, two_proceedings):
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings
    base = f"/api/proceedings/{p1.code}/documents"
    fam = api_client.post(base, {"doc_type_code": "response_civil_claim", "display_label": "Response",
                                 "party_id": pp_a.id}, format="json").json()
    v1 = fam["versions"][0]

    res = api_client.patch(f"{base}/{fam['id']}/versions/{v1['id']}",
                           {"meaningful_date": "2026-03-02", "date_kind": "filed", "summary": "Filed at registry"},
                           format="json")
    assert res.status_code == 200, res.content
    v = res.json()["versions"][0]
    assert (v["meaningful_date"], v["date_kind"], v["summary"]) == ("2026-03-02", "filed", "Filed at registry")

    # Service of the original (v1), then corrected: date, method and who was served.
    ev = api_client.post(f"{base}/{fam['id']}/events", {
        "event_kind": "served", "event_date": "2026-03-03", "family_version_id": v1["id"],
        "recipients": [{"party_id": pp_b.id, "method": "email"}],
    }, format="json").json()["events"][0]
    res = api_client.patch(f"{base}/{fam['id']}/events/{ev['id']}", {
        "event_date": "2026-03-04",
        "recipients": [{"party_id": pp_b.id, "method": "mail", "served_on": "2026-03-04"}],
    }, format="json")
    assert res.status_code == 200, res.content
    edited = res.json()["events"][0]
    assert edited["event_date"] == "2026-03-04"
    assert edited["family_version_id"] == v1["id"]
    assert [(r["method"], r["served_on"]) for r in edited["recipients"]] == [("mail", "2026-03-04")]

    res = api_client.delete(f"{base}/{fam['id']}/events/{ev['id']}")
    assert res.status_code == 200
    assert res.json()["events"] == []

    # Another proceeding cannot edit this document.
    other = api_client.patch(f"/api/proceedings/{_p2.code}/documents/{fam['id']}/versions/{v1['id']}",
                             {"summary": "x"}, format="json")
    assert other.status_code == 404
