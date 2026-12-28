"""The register: catalogue, filed letters and case separation; also the fixtures the other register tests use."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.documents.models import (
    Acquisition,
    Blob,
    DocumentVersion,
    EvidenceItem,
    FamilyLink,
    UseGrant,
)
from caseorg_core.sync.registry import unclassified
from caseorg_legal.register.models import DocumentFamily, ParagraphMapping, ReviewQueueItem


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
    p1 = Proceeding.objects.create(code="R1", court="BCSC", court_file_number="S-250001", title="Register Action 1")
    p2 = Proceeding.objects.create(code="R2", court="BCSC", court_file_number="S-250002", title="Other Action 2")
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
    item = EvidenceItem.objects.create(proceeding=proceeding, label=label, title=title, created_by=user, area=area)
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
def test_sync_registry_has_no_unclassified_models():
    assert unclassified() == []
    assert ParagraphMapping._meta.label == "register.ParagraphMapping"
    assert ReviewQueueItem._meta.label == "register.ReviewQueueItem"
