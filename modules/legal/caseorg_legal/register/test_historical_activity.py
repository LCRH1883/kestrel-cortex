"""The activity timeline in the historical register."""

from datetime import date, datetime, timezone

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .correspondence_models import CorrespondenceEntry
from .models import DocumentClass, DocumentFamily, DocumentFamilyVersion, ProceduralEvent, VersionFile
from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity
from .test_historical_shared import _doc_type, _make_evidence_version, _make_imported_email


@pytest.mark.django_db
def test_unified_activity_timeline_orders_superseded_and_operative_filings_with_version_files(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTACT", court="BCSC", court_file_number="S-251601", title="Activity Timeline Case"
    )
    dt_nocc = _doc_type("nocc", "Notice of Civil Claim")
    fam = DocumentFamily.objects.create(
        proceeding=proceeding,
        doc_type=dt_nocc,
        home_class=DocumentClass.PLEADINGS,
        display_label="Notice of Civil Claim",
        branch=DocumentFamily.Branch.MAIN,
        created_by=user,
    )
    dv_v1, _, _ = _make_evidence_version(user, proceeding, "EV-ACT-V1")
    dv_v1_clean, _, _ = _make_evidence_version(user, proceeding, "EV-ACT-V1-CLEAN")
    dv_v1_hidden, _, _ = _make_evidence_version(
        user, proceeding, "EV-ACT-V1-HID", grant_status=UseGrant.Status.REVOKED
    )
    dv_v2, _, _ = _make_evidence_version(user, proceeding, "EV-ACT-V2")
    dv_v2_redline, _, _ = _make_evidence_version(user, proceeding, "EV-ACT-V2-RED")

    v1 = DocumentFamilyVersion.objects.create(
        family=fam,
        version_number=1,
        role=DocumentFamilyVersion.Role.PRIMARY_TEXT,
        title="Notice of Civil Claim",
        meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.SUPERSEDED,
        is_current=False,
        document_version=dv_v1,
        created_by=user,
    )
    VersionFile.objects.create(
        family_version=v1, evidence_item=dv_v1_clean.evidence_item,
        kind=VersionFile.Kind.FILED_COPY, note="v1 filed copy", created_by=user,
    )
    VersionFile.objects.create(
        family_version=v1, evidence_item=dv_v1_hidden.evidence_item,
        kind=VersionFile.Kind.OTHER, note="restricted", created_by=user,
    )

    v2 = DocumentFamilyVersion.objects.create(
        family=fam,
        version_number=2,
        role=DocumentFamilyVersion.Role.AMENDED,
        predecessor=v1,
        title="Amended Notice of Civil Claim",
        meaningful_date=date(2025, 3, 15),
        date_kind=DocumentFamilyVersion.DateKind.FILED,
        status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True,
        document_version=dv_v2,
        created_by=user,
    )
    VersionFile.objects.create(
        family_version=v2, evidence_item=dv_v2_redline.evidence_item,
        kind=VersionFile.Kind.BLACKLINE, note="v2 blackline", created_by=user,
    )

    # Register correspondence sent on Feb 5
    corr_entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.LETTER,
        direction=CorrespondenceEntry.Direction.OUTGOING,
        subject="Demand for Particulars",
        correspondence_date=date(2025, 2, 5),
        sent_on=date(2025, 2, 5),
        status=CorrespondenceEntry.Status.SENT,
        created_by=user,
    )

    # Request asked Feb 10, visible response Feb 20
    req = CorrespondenceRequest.objects.create(
        origin=corr_entry,
        subject="Produce invoices",
        responsible_party="Defendant",
        asked_on=date(2025, 2, 10),
        created_by=user,
    )
    act_resp = CorrespondenceRequestActivity.objects.create(
        origin=corr_entry,
        request=req,
        kind=CorrespondenceRequestActivity.Kind.RESPONSE,
        created_by=user,
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_resp.pk).update(
        created_at=datetime(2025, 2, 20, 12, 0, tzinfo=timezone.utc)
    )

    # Proceeding-level event Mar 25
    proc_ev = ProceduralEvent.objects.create(
        proceeding=proceeding,
        family=None,
        event_kind=ProceduralEvent.Kind.HEARD,
        event_date=date(2025, 3, 25),
        title="Case planning conference",
        recorded_by=user,
    )

    resp = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-01")
    assert resp.status_code == 200
    timeline = resp.data["activity_timeline_as_of"]
    assert resp.data["summary"]["activity_count"] == len(timeline)

    expected_ids = [
        f"filing:version:{v1.id}",
        f"correspondence:entry:{corr_entry.id}:sent",
        f"request:asked:{req.id}",
        f"request:activity:{act_resp.id}",
        f"filing:version:{v2.id}",
        f"event:{proc_ev.id}",
    ]
    assert [row["activity_id"] for row in timeline] == expected_ids
    assert [row["date"] for row in timeline] == [
        "2025-01-10",
        "2025-02-05",
        "2025-02-10",
        "2025-02-20",
        "2025-03-15",
        "2025-03-25",
    ]

    v1_row = timeline[0]
    v2_row = timeline[4]
    assert v1_row["category"] == "filing"
    assert v1_row["is_operative_as_of"] is False
    assert [vf["evidence_label"] for vf in v1_row["version_files"]] == ["EV-ACT-V1-CLEAN"]
    assert v2_row["category"] == "filing"
    assert v2_row["is_operative_as_of"] is True
    assert [vf["evidence_label"] for vf in v2_row["version_files"]] == ["EV-ACT-V2-RED"]


@pytest.mark.django_db
def test_branch_filtered_activity_timeline_scopes_to_branch(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTBRACT", court="BCSC", court_file_number="S-251603", title="Branch Activity Case"
    )
    dt_nocc = _doc_type("nocc", "Notice of Civil Claim")
    dt_cc = _doc_type("counterclaim", "Counterclaim")

    main_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_nocc, home_class=DocumentClass.PLEADINGS,
        display_label="Main NOCC", branch=DocumentFamily.Branch.MAIN, created_by=user,
    )
    main_v1 = DocumentFamilyVersion.objects.create(
        family=main_fam, version_number=1, meaningful_date=date(2025, 1, 10),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    main_ev = ProceduralEvent.objects.create(
        proceeding=proceeding, family=main_fam, family_version=main_v1,
        event_kind=ProceduralEvent.Kind.SERVED, event_date=date(2025, 1, 15),
        title="Main NOCC served", recorded_by=user,
    )

    cc_fam = DocumentFamily.objects.create(
        proceeding=proceeding, doc_type=dt_cc, home_class=DocumentClass.PLEADINGS,
        display_label="Counterclaim", branch=DocumentFamily.Branch.COUNTERCLAIM, created_by=user,
    )
    cc_v1 = DocumentFamilyVersion.objects.create(
        family=cc_fam, version_number=1, meaningful_date=date(2025, 2, 1),
        date_kind=DocumentFamilyVersion.DateKind.FILED, status=DocumentFamilyVersion.Status.ACTIVE,
        is_current=True, created_by=user,
    )
    cc_ev = ProceduralEvent.objects.create(
        proceeding=proceeding, family=cc_fam, family_version=cc_v1,
        event_kind=ProceduralEvent.Kind.SERVED, event_date=date(2025, 2, 5),
        title="Counterclaim served", recorded_by=user,
    )

    # Proceeding-wide correspondence & email should NOT appear in branch-filtered queries
    CorrespondenceEntry.objects.create(
        proceeding=proceeding, channel=CorrespondenceEntry.Channel.LETTER,
        direction=CorrespondenceEntry.Direction.OUTGOING, subject="General Letter",
        correspondence_date=date(2025, 2, 2), created_by=user,
    )
    _make_imported_email(
        user, proceeding, "COR-BR-1", "General Email",
        sent_at=datetime(2025, 2, 3, 10, 0, tzinfo=timezone.utc),
    )

    cc_resp = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch=counterclaim")
    assert cc_resp.status_code == 200
    assert cc_resp.data["correspondence_emails_as_of"] == []
    assert cc_resp.data["undated_correspondence_emails"] == []
    assert [row["activity_id"] for row in cc_resp.data["activity_timeline_as_of"]] == [
        f"filing:version:{cc_v1.id}",
        f"event:{cc_ev.id}",
    ]
    assert all(row["branch"] == DocumentFamily.Branch.COUNTERCLAIM for row in cc_resp.data["activity_timeline_as_of"])

    main_resp = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01&branch=main")
    assert main_resp.status_code == 200
    assert [row["activity_id"] for row in main_resp.data["activity_timeline_as_of"]] == [
        f"filing:version:{main_v1.id}",
        f"event:{main_ev.id}",
    ]
