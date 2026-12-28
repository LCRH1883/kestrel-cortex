"""The Add window sends mail files to imports/mail-files with the same "Where did these come from?" fields as any
other file, plus whose mailbox they came from. Synthetic fixtures only."""

import datetime
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.documents.models import Acquisition


@pytest.mark.django_db
def test_mail_files_keep_date_received_conditions_and_custodian(client):
    resp = client.post(
        "/api/imports/mail-files",
        {
            "files": [SimpleUploadedFile("e.eml", fixtures.email_e())],
            "request_ids": [uuid.uuid4().hex],
            "proceeding": "C1",
            "method": "third_party",
            "received_from": "Synthetic sender's lawyer",
            "received_on": "2026-12-01",
            "conditions": "Synthetic: not for publication",
            "custodian": "jordan.lee@example.invalid",
        },
        format="multipart",
    )
    assert resp.status_code == 200, resp.content
    result = resp.json()["results"][0]
    assert result["status"] == "imported"
    acq = Acquisition.objects.get(evidence_item__label=result["label"])
    assert acq.method == "third_party"
    assert acq.received_from == "Synthetic sender's lawyer"
    assert acq.received_on == datetime.date(2026, 12, 1)
    assert acq.conditions == "Synthetic: not for publication"
    corr = Correspondence.objects.get(evidence_item__label=result["label"])
    assert corr.custodian == "jordan.lee@example.invalid"
    assert corr.direction == "incoming"


@pytest.mark.django_db
def test_mail_files_without_the_new_fields_still_import(client):
    resp = client.post(
        "/api/imports/mail-files",
        {"files": [SimpleUploadedFile("e.eml", fixtures.email_e())], "proceeding": "", "received_on": ""},
        format="multipart",
    )
    assert resp.status_code == 200, resp.content
    result = resp.json()["results"][0]
    acq = Acquisition.objects.get(evidence_item__label=result["label"])
    assert acq.received_on is None and acq.conditions == ""


@pytest.mark.django_db
def test_the_same_mail_file_again_is_recorded_separately_and_says_so(client):
    def send():
        return client.post("/api/imports/mail-files", {
            "files": [SimpleUploadedFile("e.eml", fixtures.email_e())], "request_ids": [uuid.uuid4().hex],
            "proceeding": "C1",
        }, format="multipart").json()["results"][0]

    first, second = send(), send()
    assert first["duplicate_of"] == []
    assert second["status"] == "imported" and second["label"] != first["label"]
    assert second["duplicate_of"] == [first["label"]]
