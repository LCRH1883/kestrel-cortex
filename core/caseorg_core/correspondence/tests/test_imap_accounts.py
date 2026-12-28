"""Read-only IMAP accounts: preview, import, folders, Gmail labels and archive-only mail."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import (
    Correspondence,
    EmailMessage,
    MailAccount,
    MailArchivedMessage,
    MailSyncState,
    MimePart,
    SourceMessageOccurrence,
)
from caseorg_core.documents.models import EvidenceItem, FamilyLink
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import ItemTag

from .mail_fakes import FakeIMAPClient, _fake_address, _fake_envelope

pytestmark = pytest.mark.django_db


def test_imap_readonly_preview_import_idempotency_and_uidvalidity(client, user, monkeypatch):
    monkeypatch.setenv("TEST_IMAP_SECRET", "app-pw-12345")
    acc = MailAccount.objects.create(
        name="Gmail IMAP",
        kind=MailAccount.Kind.IMAP,
        host="imap.gmail.com",
        port=993,
        use_tls=True,
        username="alice@example.invalid",
        secret_env_var="TEST_IMAP_SECRET",
        default_folder="INBOX",
        custodian="alice@example.invalid",
        created_by=user,
    )

    raw_with_att = fixtures.with_attachment(
        "Balcony repair schedule",
        "<gated-imap-101@example.invalid>",
        fixtures.schedule_pdf(),
        "schedule.pdf",
    )
    raw_plain = (
        b"From: Bob Builder <bob@example.invalid>\r\n"
        b"To: Alice <alice@example.invalid>\r\n"
        b"Subject: Quick follow-up\r\n"
        b"Date: Tue, 16 Jan 2024 10:15:00 +0000\r\n"
        b"Message-ID: <gated-imap-102@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Please review the schedule.\r\n"
    )

    imap_msgs = {
        101: {
            "envelope": _fake_envelope(
                b"Balcony repair schedule",
                _fake_address(b"Bob Builder", b"bob", b"example.invalid"),
                _fake_address(b"Alice", b"alice", b"example.invalid"),
                datetime(2024, 1, 15, 9, 0, tzinfo=timezone.utc),
                b"<gated-imap-101@example.invalid>",
            ),
            "bodystructure": (
                [(b"TEXT", b"PLAIN", None, None, None, b"7BIT", 100), (b"APPLICATION", b"PDF", None, None, None, b"BASE64", 500, None, (b"ATTACHMENT", (b"FILENAME", b"schedule.pdf")))],
                b"MIXED",
            ),
            "raw": raw_with_att,
        },
        102: {
            "envelope": _fake_envelope(
                b"Quick follow-up",
                _fake_address(b"Bob Builder", b"bob", b"example.invalid"),
                _fake_address(b"Alice", b"alice", b"example.invalid"),
                datetime(2024, 1, 16, 10, 15, tzinfo=timezone.utc),
                b"<gated-imap-102@example.invalid>",
            ),
            "bodystructure": (b"TEXT", b"PLAIN", None, None, None, b"7BIT", 40),
            "raw": raw_plain,
        },
    }

    fake1 = FakeIMAPClient(imap_msgs, uidvalidity=9001)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake1):
        prev = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "INBOX", "query": "schedule", "since": "2024-01-01", "limit": 10},
            format="json",
        )
    assert prev.status_code == 200, prev.content
    body = prev.json()
    assert body["uidvalidity"] == 9001
    assert body["uidvalidity_changed"] is False
    assert len(body["messages"]) == 2
    by_uid = {m["uid"]: m for m in body["messages"]}
    assert by_uid[101]["has_attachments"] is True
    assert by_uid[102]["has_attachments"] is False
    # Preview must NOT import anything into DB
    assert Correspondence.objects.count() == 0
    assert EmailMessage.objects.count() == 0
    assert ("select_folder", "INBOX", True) in fake1.calls
    assert fake1.logged_out is True

    # Selective import of UID 101 only into C1
    fake2 = FakeIMAPClient(imap_msgs, uidvalidity=9001)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake2):
        imp = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "INBOX", "remote_ids": ["101"]},
            format="json",
        )
    assert imp.status_code == 200, imp.content
    imp_data = imp.json()
    assert imp_data["proceeding"] == "C1"
    assert len(imp_data["imported"]) == 1
    assert imp_data["skipped"] == []
    assert imp_data["errors"] == []

    # Verify BODY.PEEK[] was used and readonly=True was enforced
    fetch_calls = [c for c in fake2.calls if c[0] == "fetch"]
    assert len(fetch_calls) == 1
    assert "BODY.PEEK[]" in fetch_calls[0][2]

    # Verify Correspondence, EmailMessage, attachment, and the fixed PDF reading copy were created
    assert Correspondence.objects.count() == 1
    msg = EmailMessage.objects.select_related("correspondence", "native_version").get()
    assert msg.correspondence.subject == "Balcony repair schedule"
    assert FamilyLink.objects.filter(parent_version=msg.native_version).count() == 1
    assert MimePart.objects.filter(message=msg, child_item__isnull=False).count() == 1
    run = ExtractionRun.objects.filter(version=msg.native_version, status=ExtractionRun.Status.READY).first()
    assert run is not None
    assert run.rendition_id is not None

    # Sync state updated
    state = MailSyncState.objects.get(account=acc, folder="INBOX")
    assert state.uidvalidity == 9001
    assert state.last_uid == 101
    assert state.last_synced_at is not None

    # Repeat import of UID 101 is 100% idempotent
    fake3 = FakeIMAPClient(imap_msgs, uidvalidity=9001)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake3):
        imp2 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "INBOX", "remote_ids": ["101"]},
            format="json",
        )
    assert imp2.status_code == 200
    imp2_data = imp2.json()
    assert imp2_data["imported"] == []
    assert len(imp2_data["skipped"]) == 1
    assert imp2_data["skipped"][0]["label"] == imp_data["imported"][0]["label"]
    assert Correspondence.objects.count() == 1

    # UIDVALIDITY change detection resets cursor safely
    fake4 = FakeIMAPClient(imap_msgs, uidvalidity=9999)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake4):
        prev_changed = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "INBOX"},
            format="json",
        )
    assert prev_changed.status_code == 200
    assert prev_changed.json()["uidvalidity"] == 9999
    assert prev_changed.json()["uidvalidity_changed"] is True
    state.refresh_from_db()
    assert state.uidvalidity == 9999
    assert state.last_uid == 0


def test_imap_allowed_folders_shared_folders_and_tag_enforcement(client, user, monkeypatch):
    monkeypatch.setenv("TEST_IMAP_TAG_SECRET", "app-pw-tag")
    created = client.post(
        "/api/correspondence/accounts",
        {
            "name": "IMAP Organized",
            "kind": "imap",
            "host": "imap.example.invalid",
            "username": "alice@example.invalid",
            "secret_env_var": "TEST_IMAP_TAG_SECRET",
            "default_folder": "Shared/CaseA",
            "shared_mailbox": "Shared/",
            "allowed_folders": ["Shared/CaseA", "INBOX"],
            "required_tags": ["CaseA", "Important"],
            "tag_match_mode": "any",
            "auto_apply_tags": True,
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    acc_id = created.json()["id"]
    assert created.json()["allowed_folders"] == ["Shared/CaseA", "INBOX"]
    assert created.json()["required_tags"] == ["CaseA", "Important"]

    # PATCH updates filter rules
    patched = client.patch(
        f"/api/correspondence/accounts/{acc_id}",
        {"tag_match_mode": "all", "required_tags": ["CaseA"]},
        format="json",
    )
    assert patched.status_code == 200, patched.content
    assert patched.json()["tag_match_mode"] == "all"
    assert patched.json()["required_tags"] == ["CaseA"]

    raw_tagged = (
        b"From: Bob <bob@example.invalid>\r\n"
        b"To: Alice <alice@example.invalid>\r\n"
        b"Subject: Tagged update\r\n"
        b"Date: Thu, 18 Jan 2024 08:00:00 +0000\r\n"
        b"Message-ID: <imap-tagged-201@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nTagged body.\r\n"
    )
    raw_untagged = (
        b"From: Bob <bob@example.invalid>\r\n"
        b"To: Alice <alice@example.invalid>\r\n"
        b"Subject: Untagged newsletter\r\n"
        b"Date: Thu, 18 Jan 2024 09:00:00 +0000\r\n"
        b"Message-ID: <imap-untagged-202@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nUntagged body.\r\n"
    )
    imap_msgs = {
        201: {
            "envelope": _fake_envelope(
                b"Tagged update",
                _fake_address(b"Bob", b"bob", b"example.invalid"),
                _fake_address(b"Alice", b"alice", b"example.invalid"),
                datetime(2024, 1, 18, 8, 0, tzinfo=timezone.utc),
                b"<imap-tagged-201@example.invalid>",
            ),
            "bodystructure": (b"TEXT", b"PLAIN", None, None, None, b"7BIT", 30),
            "flags": (b"\\Seen", b"CaseA", b"Priority"),
            "raw": raw_tagged,
        },
        202: {
            "envelope": _fake_envelope(
                b"Untagged newsletter",
                _fake_address(b"Bob", b"bob", b"example.invalid"),
                _fake_address(b"Alice", b"alice", b"example.invalid"),
                datetime(2024, 1, 18, 9, 0, tzinfo=timezone.utc),
                b"<imap-untagged-202@example.invalid>",
            ),
            "bodystructure": (b"TEXT", b"PLAIN", None, None, None, b"7BIT", 30),
            "flags": (b"\\Seen",),
            "raw": raw_untagged,
        },
    }

    # Folder listing flags shared and allowed folders
    fake_folders = FakeIMAPClient(imap_msgs)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake_folders):
        f_resp = client.get(f"/api/correspondence/accounts/{acc_id}/folders")
    assert f_resp.status_code == 200, f_resp.content
    by_name = {f["name"]: f for f in f_resp.json()["folders"]}
    assert by_name["Shared/CaseA"]["shared"] is True
    assert by_name["Shared/CaseA"]["allowed"] is True
    assert by_name["Archive"]["allowed"] is False

    # Disallowed folder is rejected before connecting
    disallowed = client.post(
        f"/api/correspondence/accounts/{acc_id}/preview",
        {"folder": "Archive"},
        format="json",
    )
    assert disallowed.status_code == 400
    assert "allowed folders" in disallowed.json()["detail"].lower()

    # Preview returns only messages with required tag CaseA
    fake_prev = FakeIMAPClient(imap_msgs)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake_prev):
        prev = client.post(
            f"/api/correspondence/accounts/{acc_id}/preview",
            {"folder": "Shared/CaseA"},
            format="json",
        )
    assert prev.status_code == 200, prev.content
    msgs = prev.json()["messages"]
    assert [m["uid"] for m in msgs] == [201]
    assert msgs[0]["tags"] == ["CaseA", "Priority"]

    # Import enforces required tags server-side: 202 is filtered_out, 201 is imported and auto-tagged
    fake_imp = FakeIMAPClient(imap_msgs)
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake_imp):
        imp = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc_id}/import",
            {"folder": "Shared/CaseA", "remote_ids": ["201", "202"]},
            format="json",
        )
    assert imp.status_code == 200, imp.content
    idata = imp.json()
    assert len(idata["imported"]) == 1
    assert idata["imported"][0]["remote_id"] == "201"
    assert len(idata["filtered_out"]) == 1
    assert idata["filtered_out"][0]["remote_id"] == "202"
    assert Correspondence.objects.count() == 1

    ev = EvidenceItem.objects.get(label=idata["imported"][0]["label"])
    applied_names = sorted(ItemTag.objects.filter(item=ev).values_list("tag__name", flat=True))
    assert applied_names == ["CaseA", "Priority"]


def test_imap_gmail_x_gm_labels_search_and_fetch(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GMAIL_PASS", "gmail-app-pw")
    acc = MailAccount.objects.create(
        name="Gmail Labels",
        kind=MailAccount.Kind.IMAP,
        host="imap.gmail.com",
        username="user@example.invalid",
        secret_env_var="TEST_GMAIL_PASS",
        default_folder="INBOX",
        required_tags=["Case-2026"],
        created_by=user,
    )
    raw_msg = (
        b"From: Sender <s@example.invalid>\r\n"
        b"To: User <user@example.invalid>\r\n"
        b"Subject: Gmail labeled email\r\n"
        b"Date: Sat, 20 Jan 2024 12:00:00 +0000\r\n"
        b"Message-ID: <gmail-label-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nHello.\r\n"
    )
    msgs = {
        301: {
            "envelope": _fake_envelope(
                b"Gmail labeled email",
                _fake_address(b"Sender", b"s", b"example.invalid"),
                _fake_address(b"User", b"user", b"example.invalid"),
                datetime(2024, 1, 20, 12, 0, tzinfo=timezone.utc),
                b"<gmail-label-1@example.invalid>",
            ),
            "bodystructure": (b"TEXT", b"PLAIN", None, None, None, b"7BIT", 20),
            "flags": (b"\\Seen",),
            "gm_labels": (b"\\Inbox", b"Case-2026"),
            "raw": raw_msg,
        },
    }
    fake_gmail = FakeIMAPClient(msgs, capabilities=(b"X-GM-EXT-1",))
    with patch("caseorg_core.correspondence.connectors.imap.IMAPClient", return_value=fake_gmail):
        prev = client.post(f"/api/correspondence/accounts/{acc.id}/preview", {"folder": "INBOX"}, format="json")
    assert prev.status_code == 200, prev.content
    assert [m["uid"] for m in prev.json()["messages"]] == [301]
    assert prev.json()["messages"][0]["tags"] == ["Case-2026"]
    search_calls = [c for c in fake_gmail.calls if c[0] == "search"]
    assert search_calls and "X-GM-RAW" in search_calls[0][1]
    fetch_calls = [c for c in fake_gmail.calls if c[0] == "fetch"]
    assert fetch_calls and "X-GM-LABELS" in fetch_calls[0][2]


def test_imap_archive_only_never_refetches_after_local_deletion(client, user, monkeypatch):
    monkeypatch.setenv("TEST_IMAP_ARCHIVE_PASS", "pw")
    acc = MailAccount.objects.create(
        name="Archive-only IMAP",
        kind=MailAccount.Kind.IMAP,
        host="imap.example.invalid",
        port=993,
        use_tls=True,
        username="counsel@example.invalid",
        secret_env_var="TEST_IMAP_ARCHIVE_PASS",
        default_folder="INBOX",
        created_by=user,
    )
    raw = (
        b"From: Sender <s@example.invalid>\r\n"
        b"To: Counsel <counsel@example.invalid>\r\n"
        b"Subject: IMAP Archive Once\r\n"
        b"Date: Mon, 22 Jan 2024 09:00:00 +0000\r\n"
        b"Message-ID: <imap-archive-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nArchived once.\r\n"
    )
    env = _fake_envelope(
        b"IMAP Archive Once",
        _fake_address(b"Sender", b"s", b"example.invalid"),
        _fake_address(b"Counsel", b"counsel", b"example.invalid"),
        datetime(2024, 1, 22, 9, 0, tzinfo=timezone.utc),
        b"<imap-archive-1@example.invalid>",
    )
    body_struct = (b"text", b"plain", None, None, None, b"7bit", len(raw), 1)
    fake_imap = FakeIMAPClient({42: {"raw": raw, "envelope": env, "bodystructure": body_struct}}, uidvalidity=500)

    with patch("caseorg_core.correspondence.connectors.imap._connect", return_value=fake_imap):
        imp1 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "INBOX", "remote_ids": ["42"]},
            format="json",
        )
    assert imp1.status_code == 200, imp1.content
    assert len(imp1.json()["imported"]) == 1
    assert MailArchivedMessage.objects.filter(account=acc, remote_id="42").count() == 1

    # Delete local correspondence records in the app
    msg = EmailMessage.objects.get()
    corr = msg.correspondence
    ev_item = corr.evidence_item
    SourceMessageOccurrence.objects.filter(acquisition__evidence_item=ev_item).delete()
    msg.delete()
    corr.delete()
    assert Correspondence.objects.count() == 0

    # Re-importing UID 42 makes ZERO IMAP connections
    with patch("caseorg_core.correspondence.connectors.imap._connect", side_effect=AssertionError("Must not connect to IMAP")):
        imp2 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "INBOX", "remote_ids": ["42"]},
            format="json",
        )
    assert imp2.status_code == 200, imp2.content
    assert imp2.json()["imported"] == []
    assert len(imp2.json()["skipped"]) == 1
    assert imp2.json()["skipped"][0]["already_archived"] is True
    assert Correspondence.objects.count() == 0

    # Even if UIDVALIDITY changes and the same email gets UID 99, Message-ID ledger blocks re-import
    fake_imap_new_uid = FakeIMAPClient({99: {"raw": raw, "envelope": env, "bodystructure": body_struct}}, uidvalidity=501)
    with patch("caseorg_core.correspondence.connectors.imap._connect", return_value=fake_imap_new_uid):
        imp3 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "INBOX", "remote_ids": ["99"]},
            format="json",
        )
    assert imp3.status_code == 200, imp3.content
    assert imp3.json()["imported"] == []
    assert len(imp3.json()["skipped"]) == 1
    assert imp3.json()["skipped"][0]["already_archived"] is True
    assert Correspondence.objects.count() == 0
