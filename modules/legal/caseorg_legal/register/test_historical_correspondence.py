"""Letters, requests and imported emails in the historical register."""

from datetime import date, datetime, timezone

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence, MimePart
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.review.models import Restriction
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity
from .test_historical_shared import _make_evidence_version, _make_imported_email


@pytest.mark.django_db
def test_correspondence_entries_and_requests_point_in_time_and_visibility(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTCR", court="BCSC", court_file_number="S-251504", title="Correspondence Case"
    )
    dv_vis_email, _, _ = _make_evidence_version(user, proceeding, "EV-MAIL-VIS", grant_status=UseGrant.Status.APPROVED)
    dv_hid_email, _, _ = _make_evidence_version(user, proceeding, "EV-MAIL-HID", grant_status=UseGrant.Status.REVOKED)
    dv_hid_promo, _, _ = _make_evidence_version(user, proceeding, "EV-PROMO-HID", grant_status=UseGrant.Status.REVOKED)

    origin = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.LETTER,
        direction=CorrespondenceEntry.Direction.OUTGOING,
        subject="Demand for Documents",
        status=CorrespondenceEntry.Status.SENT,
        correspondence_date=date(2025, 2, 1),
        signed_on=date(2025, 2, 5),
        sent_on=date(2025, 2, 10),
        source_email=dv_vis_email.evidence_item,
        promoted_evidence=dv_hid_promo.evidence_item,
        created_by=user,
    )
    undated_entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.MEMO,
        subject="Undated Internal Letter Draft",
        created_by=user,
    )
    hidden_origin = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.EMAIL,
        subject="Restricted Email Thread",
        correspondence_date=date(2025, 2, 1),
        source_email=dv_hid_email.evidence_item,
        created_by=user,
    )
    resp_entry_vis = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.EMAIL,
        direction=CorrespondenceEntry.Direction.INCOMING,
        subject="Partial Production Cover Email",
        status=CorrespondenceEntry.Status.RECEIVED,
        correspondence_date=date(2025, 3, 10),
        source_email=dv_vis_email.evidence_item,
        created_by=user,
    )
    resp_ver_vis = CorrespondenceEntryVersion.objects.create(
        entry=resp_entry_vis, version_number=1,
        stage=CorrespondenceEntryVersion.Stage.RECEIVED_COPY,
        document_version=dv_vis_email, dated_on=date(2025, 3, 10), created_by=user,
    )

    # Request 1: asked Feb 1, closed Apr 1 -> open on Mar 1, closed on Apr 10
    req1 = CorrespondenceRequest.objects.create(
        origin=origin, subject="Produce bank statements",
        responsible_party="Opposing Counsel",
        asked_on=date(2025, 2, 1), deadline=date(2025, 3, 1), deadline_source="Demand letter",
        status=CorrespondenceRequest.Status.CLOSED, created_by=user,
    )
    act_close = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=req1, kind=CorrespondenceRequestActivity.Kind.CLOSE, created_by=user,
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_close.pk).update(
        created_at=datetime(2025, 4, 1, 14, 0, tzinfo=timezone.utc)
    )

    # Request 2: asked Feb 1, partial response Mar 10, closed Mar 25, reopened Apr 5;
    # also has an activity referencing a restricted email which must not leak
    req2 = CorrespondenceRequest.objects.create(
        origin=origin, subject="Produce invoices",
        responsible_party="Opposing Counsel",
        asked_on=date(2025, 2, 1), status=CorrespondenceRequest.Status.OPEN, created_by=user,
    )
    act_resp = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=req2, kind=CorrespondenceRequestActivity.Kind.RESPONSE,
        source_entry=resp_entry_vis, source_version=resp_ver_vis, created_by=user,
    )
    act_hid_resp = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=req2, kind=CorrespondenceRequestActivity.Kind.RESPONSE,
        source_entry=hidden_origin, created_by=user,
    )
    act_close2 = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=req2, kind=CorrespondenceRequestActivity.Kind.CLOSE, created_by=user,
    )
    act_reopen2 = CorrespondenceRequestActivity.objects.create(
        origin=origin, request=req2, kind=CorrespondenceRequestActivity.Kind.REOPEN, created_by=user,
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_resp.pk).update(
        created_at=datetime(2025, 3, 10, 12, 0, tzinfo=timezone.utc)
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_hid_resp.pk).update(
        created_at=datetime(2025, 2, 15, 12, 0, tzinfo=timezone.utc)
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_close2.pk).update(
        created_at=datetime(2025, 3, 25, 12, 0, tzinfo=timezone.utc)
    )
    CorrespondenceRequestActivity.objects.filter(pk=act_reopen2.pk).update(
        created_at=datetime(2025, 4, 5, 12, 0, tzinfo=timezone.utc)
    )

    # Request on hidden origin must never leak
    CorrespondenceRequest.objects.create(
        origin=hidden_origin, subject="Hidden Request",
        responsible_party="Hidden Party", asked_on=date(2025, 2, 1), created_by=user,
    )

    # Jan 15: before asked_on & correspondence_date
    jan15 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-01-15")
    assert jan15.status_code == 200
    assert jan15.data["correspondence_requests_as_of"] == []
    assert jan15.data["correspondence_entries_as_of"] == []
    assert [e["id"] for e in jan15.data["undated_correspondence_entries"]] == [undated_entry.id]

    # Feb 6: origin signed Feb 5 but not yet sent (Feb 10); promoted_evidence restricted -> None
    feb6 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-02-06")
    assert feb6.status_code == 200
    entries_feb6 = {e["id"]: e for e in feb6.data["correspondence_entries_as_of"]}
    assert set(entries_feb6.keys()) == {origin.id}
    assert entries_feb6[origin.id]["status_as_of"] == "signed"
    assert entries_feb6[origin.id]["signed_on"] == "2025-02-05"
    assert entries_feb6[origin.id]["sent_on"] is None
    assert entries_feb6[origin.id]["promoted_evidence"] is None
    assert entries_feb6[origin.id]["source_email"]["label"] == "EV-MAIL-VIS"

    # Mar 1: req1 is open (closes Apr 1); req2 is open (restricted Feb 15 response ignored)
    mar1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert mar1.status_code == 200
    reqs_mar1 = {r["id"]: r for r in mar1.data["correspondence_requests_as_of"]}
    assert set(reqs_mar1.keys()) == {req1.id, req2.id}
    assert reqs_mar1[req1.id]["status_as_of"] == "open"
    assert reqs_mar1[req1.id]["current_status"] == "closed"
    assert reqs_mar1[req2.id]["status_as_of"] == "open"
    assert reqs_mar1[req2.id]["activities_as_of"] == []

    # Mar 15: req2 got visible response Mar 10 -> status_as_of="partial"
    mar15 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-15")
    reqs_mar15 = {r["id"]: r for r in mar15.data["correspondence_requests_as_of"]}
    assert reqs_mar15[req1.id]["status_as_of"] == "open"
    assert reqs_mar15[req2.id]["status_as_of"] == "partial"
    assert len(reqs_mar15[req2.id]["activities_as_of"]) == 1
    assert reqs_mar15[req2.id]["activities_as_of"][0]["source"]["evidence_label"] == "EV-MAIL-VIS"

    # Apr 10: req1 is closed (Apr 1); req2 was closed Mar 25 then reopened Apr 5 -> open
    apr10 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-04-10")
    reqs_apr10 = {r["id"]: r for r in apr10.data["correspondence_requests_as_of"]}
    assert reqs_apr10[req1.id]["status_as_of"] == "closed"
    assert reqs_apr10[req2.id]["status_as_of"] == "open"


@pytest.mark.django_db
def test_imported_email_reconstruction_dedup_attachments_and_visibility(user, client):
    proceeding = Proceeding.objects.create(
        code="HISTMAIL", court="BCSC", court_file_number="S-251602", title="Imported Emails Case"
    )

    # 1. Visible unlogged email dated Feb 12 with 1 visible + 1 revoked attachment
    corr_vis, msg_vis, dv_vis, _, _ = _make_imported_email(
        user, proceeding, "COR-VIS-1", "Settlement proposal",
        sent_at=datetime(2025, 2, 12, 15, 30, tzinfo=timezone.utc),
        direction=Correspondence.Direction.INCOMING,
        sender=("Opposing Counsel", "counsel@example.test"),
        recipients=[("Pat Plaintiff", "pat@example.test")],
    )
    att_vis_dv, att_vis_acq, _ = _make_evidence_version(user, proceeding, "COR-ATT-VIS")
    att_hid_dv, att_hid_acq, _ = _make_evidence_version(
        user, proceeding, "COR-ATT-HID", grant_status=UseGrant.Status.REVOKED
    )
    MimePart.objects.create(
        message=msg_vis, path="1.1", order=1, content_type="application/pdf",
        filename="proposal.pdf", role=MimePart.Role.ATTACHMENT, child_item=att_vis_dv.evidence_item,
    )
    FamilyLink.objects.create(
        parent_version=dv_vis, child_item=att_vis_dv.evidence_item, child_version=att_vis_dv,
        child_acquisition=att_vis_acq, role=FamilyLink.Role.ATTACHMENT, locator="1.1", filename="proposal.pdf",
        occurrence=1,
    )
    MimePart.objects.create(
        message=msg_vis, path="1.2", order=2, content_type="application/pdf",
        filename="secret.pdf", role=MimePart.Role.ATTACHMENT, child_item=att_hid_dv.evidence_item,
    )
    FamilyLink.objects.create(
        parent_version=dv_vis, child_item=att_hid_dv.evidence_item, child_version=att_hid_dv,
        child_acquisition=att_hid_acq, role=FamilyLink.Role.ATTACHMENT, locator="1.2", filename="secret.pdf",
        occurrence=2,
    )

    # 2. Visible email already linked to CorrespondenceEntry.source_email -> MUST be excluded (no double counting)
    corr_linked, _, dv_linked, _, _ = _make_imported_email(
        user, proceeding, "COR-LINKED", "Already logged email",
        sent_at=datetime(2025, 2, 10, 9, 0, tzinfo=timezone.utc),
    )
    linked_entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.EMAIL,
        direction=CorrespondenceEntry.Direction.INCOMING,
        subject="Already logged email",
        correspondence_date=date(2025, 2, 10),
        source_email=dv_linked.evidence_item,
        status=CorrespondenceEntry.Status.RECEIVED,
        created_by=user,
    )

    # 3. Undated visible email -> MUST appear in undated_correspondence_emails, never invent date
    corr_undated, _, _, _, _ = _make_imported_email(
        user, proceeding, "COR-UNDATED", "Undated email copy", sent_at=None, received_at=None,
    )

    # 4. Post-dated email (Apr 1 > Mar 1) -> excluded as of Mar 1
    _make_imported_email(
        user, proceeding, "COR-FUTURE", "Later April email",
        sent_at=datetime(2025, 4, 1, 10, 0, tzinfo=timezone.utc),
    )

    # 5. Revoked email -> MUST never leak
    _make_imported_email(
        user, proceeding, "COR-REVOKED", "Revoked confidential email",
        sent_at=datetime(2025, 2, 5, 10, 0, tzinfo=timezone.utc),
        grant_status=UseGrant.Status.REVOKED,
    )

    # 6. Sealed email -> MUST never leak
    _, _, dv_sealed, acq_sealed, _ = _make_imported_email(
        user, proceeding, "COR-SEALED", "Sealed confidential email",
        sent_at=datetime(2025, 2, 6, 10, 0, tzinfo=timezone.utc),
    )
    Restriction.objects.create(
        item=dv_sealed.evidence_item,
        category=Restriction.Category.SEALED,
        basis="Court seal",
        created_by=user,
    )

    mar1 = client.get(f"/api/proceedings/{proceeding.code}/register/as-of?date=2025-03-01")
    assert mar1.status_code == 200
    emails = mar1.data["correspondence_emails_as_of"]
    undated = mar1.data["undated_correspondence_emails"]
    assert mar1.data["summary"]["correspondence_email_count"] == 1
    assert mar1.data["summary"]["undated_correspondence_email_count"] == 1

    assert [e["id"] for e in emails] == [corr_vis.id]
    row = emails[0]
    assert row["evidence_label"] == "COR-VIS-1"
    assert row["subject"] == "Settlement proposal"
    assert row["sender"] == "Opposing Counsel <counsel@example.test>"
    assert row["recipients"] == ["Pat Plaintiff <pat@example.test>"]
    assert row["effective_date"] == "2025-02-12"
    assert row["direction"] == Correspondence.Direction.INCOMING
    assert row["attachment_count"] == 1
    assert row["attachments"] == [{"evidence_label": "COR-ATT-VIS", "filename": "proposal.pdf"}]

    # Linked email appears once (via register entry), not duplicated in correspondence_emails_as_of
    assert [e["id"] for e in mar1.data["correspondence_entries_as_of"]] == [linked_entry.id]
    assert all(e["id"] != corr_linked.id for e in emails)

    # Undated email surfaced transparently
    assert [u["id"] for u in undated] == [corr_undated.id]
    assert undated[0]["reason"] == "Email date not recorded; presence cannot be assumed."

    # Activity timeline contains linked entry AND unlogged email in chronological order, never revoked/sealed/future
    act_ids = [a["activity_id"] for a in mar1.data["activity_timeline_as_of"]]
    assert act_ids == [
        f"correspondence:entry:{linked_entry.id}",
        f"correspondence:email:{corr_vis.id}",
    ]
