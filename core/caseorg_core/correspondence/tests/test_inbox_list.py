"""The correspondence inbox list: column widths and date order."""

from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.correspondence.models import MailAccount, MailArchivedMessage

pytestmark = pytest.mark.django_db


def test_correspondence_column_widths_are_private_and_each_column_saves_separately(client):
    from django.contrib.auth import get_user_model

    endpoint = "/api/correspondence/inbox-columns"
    assert client.get(endpoint).json() == {"widths": {}}
    assert client.patch(endpoint, {"column": "subject", "width": 460}, format="json").status_code == 200
    assert client.patch(endpoint, {"column": "from", "width": 180}, format="json").status_code == 200
    assert client.patch(endpoint, {"column": "subject", "width": 1}, format="json").status_code == 400
    assert client.get(endpoint).json() == {"widths": {"subject": 460, "from": 180}}
    client.force_authenticate(user=get_user_model().objects.create_user(username="another-reviewer"))
    assert client.get(endpoint).json() == {"widths": {}}


def test_correspondence_inbox_sorts_by_sent_date_instead_of_import_date(client, user):
    account = MailAccount.objects.create(name="Shared", kind="microsoft_graph", created_by=user)

    def add_message(subject, date_header="", sender=""):
        address = f"{subject.casefold()}@example.invalid"
        from_header = f"{sender} <{address}>" if sender else address
        message = (
            f"From: {from_header}\r\nSubject: {subject}\r\nMessage-ID: <{subject}@example.invalid>\r\n"
            f"{date_header}\r\nMessage body.\r\n"
        )
        response = client.post("/api/imports/mail-files", {
            "files": SimpleUploadedFile(f"{subject}.eml", message.encode()), "destination": "correspondence",
        }, format="multipart")
        assert response.status_code == 200, response.content
        label = response.json()["results"][0]["label"]
        MailArchivedMessage.objects.create(account=account, folder="selected-folder", remote_id=subject, evidence_label=label)
        return label

    latest = add_message("Alpha", "Date: Mon, 06 May 2024 09:12:00 -0700\r\n", sender="Zoe")
    oldest = add_message("Charlie", "Date: Mon, 06 May 2024 10:00:00 +0000\r\n")
    undated = add_message("bravo", sender="Amy")
    folder = {"correspondence": 1, "no_case": 1, "mail_account": account.pk, "mail_folder": "selected-folder"}

    def results(**params):
        response = client.get("/api/inbox", {**folder, **params})
        assert response.status_code == 200, response.content
        return response.json()["results"]

    rows = results()
    assert [row["label"] for row in rows] == [latest, oldest, undated]
    assert rows[0]["sent_at"] and rows[-1]["sent_at"] is None
    assert (rows[0]["sender_name"], rows[0]["sender_address"]) == ("Zoe", "alpha@example.invalid")
    assert [row["label"] for row in results(sort="from")] == [undated, oldest, latest]
    assert [row["label"] for row in results(sort="sent")] == [oldest, latest, undated]
    assert [row["label"] for row in results(sort="subject")] == [latest, undated, oldest]
    assert [row["label"] for row in results(sort="-added")] == [undated, oldest, latest]
