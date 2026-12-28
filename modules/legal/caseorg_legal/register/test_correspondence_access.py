"""A saved entry and its requests follow the email that supplied the headers."""

from datetime import date, datetime, timezone

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, UseGrant
from caseorg_core.documents.scope import visible_item_and_version_ids
from caseorg_core.sync.export_scope import ExportScope

from ..analysis.services.timeline_records import record_rows
from .models import CorrespondenceEntry, CorrespondenceEntryVersion, CorrespondenceRequest
from .reconstruction_correspondence import reconstruct_correspondence_as_of
from .test_correspondence_features import case_setup, client_authed, user, _make_email  # noqa: F401


@pytest.mark.parametrize("other_version", [False, True])
def test_entry_and_requests_follow_the_native_message(user, client_authed, case_setup, other_version):
    p, *_ = case_setup
    mail, _ = _make_email(user, p, "COR-0901", "West gate", datetime(2026, 4, 12, 12, tzinfo=timezone.utc))
    approved = UseGrant.objects.get(acquisition__evidence_item=mail)
    if other_version:
        blob = Blob.objects.create(sha256="b" * 64, size=4, media_type="text/plain", relative_path="test/note.txt")
        DocumentVersion.objects.create(evidence_item=mail, blob=blob, number=2, kind="text", created_by=user)
        other = Acquisition.objects.create(evidence_item=mail, blob=blob, original_filename="note.txt",
                                           method=Acquisition.Method.OTHER, origin_proceeding=p,
                                           request_id="req-note", created_by=user)
        UseGrant.objects.create(acquisition=other, proceeding=p, status=UseGrant.Status.APPROVED, reviewed_by=user)
    base = f"/api/proceedings/{p.code}/case-correspondence"
    link = {"email_label": mail.label}
    tracked = client_authed.post(f"{base}/from-email", link, format="json")
    assert tracked.status_code == 201
    entry = CorrespondenceEntry.objects.get(pk=tracked.json()["id"])
    version = entry.versions.get()
    assert version.document_version.number == 1
    request = CorrespondenceRequest.objects.create(origin=entry, subject="Please send map", asked_on=date(2026, 4, 12),
                                                   created_by=user)
    url = f"{base}/{entry.pk}"
    rows = [entry, version, request]
    assert client_authed.get(url).status_code == 200
    for row in rows:
        assert ExportScope(user).allowed(type(row), {row.pk}) == {row.pk}

    approved.status = UseGrant.Status.REVOKED
    approved.save(update_fields=["status"])
    data = client_authed.get(base).json()
    assert not data["items"] and not any(data["counts"].values())
    assert not client_authed.get(f"{base}/requests").json()
    assert not any(r["label"] == mail.title for r in record_rows(p, "documents"))
    assert not any(reconstruct_correspondence_as_of(p, date(2027, 1, 3), *visible_item_and_version_ids(p)))
    for suffix in ("", "/requests", "/download", f"/versions/{version.pk}/download"):
        assert client_authed.get(url + suffix).status_code == 404
    assert client_authed.patch(url, {"subject": "Changed"}, format="json").status_code == 404
    assert client_authed.post(url + "/versions", {"body_text": "New"}, format="json").status_code == 404
    assert client_authed.post(url + "/upload-version", {
        "file": SimpleUploadedFile("dispatch.txt", b"Another copy"), "stage": "sent_copy",
    }, format="multipart").status_code == 404
    assert client_authed.post(url + "/promote-evidence", {}, format="json").status_code == 404
    assert client_authed.post(base + "/from-email", link, format="json").status_code == 404
    assert client_authed.delete(url).status_code == 404
    for row in rows:
        assert not ExportScope(user).allowed(type(row), {row.pk})
    assert CorrespondenceEntryVersion.objects.filter(entry=entry).count() == 1
    approved.status = UseGrant.Status.APPROVED
    approved.save(update_fields=["status"])
    assert client_authed.get(url).json()["subject"] == entry.subject
