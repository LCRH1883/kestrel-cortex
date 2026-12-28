"""Read-only Microsoft Graph accounts: preview, import, shared mailboxes, categories and archive-only mail."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import (
    Correspondence,
    EmailMessage,
    MailAccount,
    MailArchivedMessage,
    SourceMessageOccurrence,
)
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import ItemTag

from .mail_fakes import FakeHTTPResponse, SHARED_GRAPH, SHARED_MAILBOX

pytestmark = pytest.mark.django_db


def test_graph_readonly_preview_import_and_idempotency(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_TOKEN", "oauth-bearer-token-abc")
    acc = MailAccount.objects.create(
        name="Office 365",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        host="graph.microsoft.com",
        username="counsel@example.invalid",
        secret_env_var="TEST_GRAPH_TOKEN",
        allowed_folders=["Inbox"],
        tenant_id="common",
        client_id="00000000-0000-0000-0000-000000000001",
        default_folder="Inbox",
        custodian="counsel@example.invalid",
        created_by=user,
    )

    long_graph_id = "AAMkAGI2TG93AAA" + ("X" * 90)
    raw_mime = (
        b"From: Opposing Counsel <opp@example.invalid>\r\n"
        b"To: Counsel <counsel@example.invalid>\r\n"
        b"Subject: Disclosure letter\r\n"
        b"Date: Wed, 17 Jan 2024 14:30:00 +0000\r\n"
        b"Message-ID: <gated-graph-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Enclosed please find our disclosure list.\r\n"
    )
    requests_seen: list[tuple[str, str]] = []

    def fake_urlopen(req, timeout=30):
        method = req.get_method()
        assert method == "GET", f"Graph connector must only issue GET requests, got {method}"
        assert req.get_header("Authorization") == "Bearer oauth-bearer-token-abc"
        requests_seen.append((method, req.full_url))
        if "/$value" in req.full_url:
            return FakeHTTPResponse(raw_mime)
        payload = {
            "value": [
                {
                    "id": long_graph_id,
                    "subject": "Disclosure letter",
                    "from": {"emailAddress": {"name": "Opposing Counsel", "address": "opp@example.invalid"}},
                    "toRecipients": [{"emailAddress": {"name": "Counsel", "address": "counsel@example.invalid"}}],
                    "receivedDateTime": "2024-01-17T14:30:00Z",
                    "hasAttachments": False,
                    "internetMessageId": "<gated-graph-1@example.invalid>",
                }
            ]
        }
        return FakeHTTPResponse(json.dumps(payload).encode("utf-8"))

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        prev = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "Inbox", "since": "2024-01-01", "limit": 20},
            format="json",
        )
    assert prev.status_code == 200, prev.content
    pdata = prev.json()
    assert len(pdata["messages"]) == 1
    assert pdata["messages"][0]["remote_id"] == long_graph_id
    assert pdata["messages"][0]["subject"] == "Disclosure letter"
    assert "$select=" in requests_seen[0][1]
    assert Correspondence.objects.count() == 0

    # Import into the unassigned Correspondence Inbox.
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        imp = client.post(
            f"/api/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": [long_graph_id]},
            format="json",
        )
    assert imp.status_code == 200, imp.content
    idata = imp.json()
    assert idata["proceeding"] is None
    assert len(idata["imported"]) == 1
    assert not UseGrant.objects.exists()
    assert len(idata["imported"][0]["request_id"]) <= 64
    assert requests_seen[-1][1].endswith(f"/me/mailFolders/Inbox/messages/{long_graph_id}/$value")
    assert Correspondence.objects.count() == 1
    msg = EmailMessage.objects.get()
    assert msg.correspondence.subject == "Disclosure letter"
    run = ExtractionRun.objects.filter(version=msg.native_version, status=ExtractionRun.Status.READY).first()
    assert run is not None and run.rendition_id is not None

    # Repeat import is idempotent
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        imp2 = client.post(
            f"/api/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": [long_graph_id]},
            format="json",
        )
    assert imp2.status_code == 200
    assert imp2.json()["imported"] == []
    assert len(imp2.json()["skipped"]) == 1
    assert Correspondence.objects.count() == 1


def test_graph_shared_mailbox_folders_and_category_filtering(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_SHARED_TOKEN", "oauth-shared-token")
    acc = MailAccount.objects.create(
        name="Shared Legal Mailbox",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        proceeding=Proceeding.objects.get(code="C1"),
        host="graph.microsoft.com",
        username="counsel@example.invalid",
        secret_env_var="TEST_GRAPH_SHARED_TOKEN",
        default_folder="Inbox",
        shared_mailbox=SHARED_MAILBOX,
        allowed_folders=["Inbox", "folder-child-1"],
        required_tags=["Matter-101"],
        tag_match_mode="any",
        auto_apply_tags=True,
        created_by=user,
    )

    raw_mime = (
        b"From: Client <client@example.invalid>\r\n"
        b"To: Shared Team <shared-team@example.invalid>\r\n"
        b"Subject: Signed agreement\r\n"
        b"Date: Fri, 19 Jan 2024 11:00:00 +0000\r\n"
        b"Message-ID: <graph-shared-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nAttached.\r\n"
    )
    urls_seen: list[str] = []

    def fake_urlopen(req, timeout=30):
        assert req.get_method() == "GET"
        urls_seen.append(req.full_url)
        url = req.full_url
        if "/mailFolders?" in url:
            return FakeHTTPResponse(
                json.dumps(
                    {
                        "value": [
                            {"id": "Inbox", "displayName": "Inbox", "childFolderCount": 1, "totalItemCount": 5},
                            {"id": "Archive", "displayName": "Archive", "childFolderCount": 0, "totalItemCount": 12},
                        ]
                    }
                ).encode("utf-8")
            )
        if "/childFolders?" in url:
            return FakeHTTPResponse(
                json.dumps(
                    {
                        "value": [
                            {"id": "folder-child-1", "displayName": "Disputes", "totalItemCount": 3},
                        ]
                    }
                ).encode("utf-8")
            )
        if "/messages/msg-no-tag/$value" in url:
            raise AssertionError("An excluded message must not be downloaded.")
        if "/messages/msg-ok/$value" in url:
            return FakeHTTPResponse(raw_mime)
        if "/messages/msg-ok?" in url:
            return FakeHTTPResponse(
                json.dumps({"id": "msg-ok", "subject": "Signed agreement", "categories": ["Matter-101"]}).encode("utf-8")
            )
        if "/messages/msg-no-tag?" in url:
            return FakeHTTPResponse(
                json.dumps({"id": "msg-no-tag", "subject": "Other", "categories": ["Personal"]}).encode("utf-8")
            )
        # Preview messages list
        return FakeHTTPResponse(
            json.dumps(
                {
                    "value": [
                        {
                            "id": "msg-ok",
                            "subject": "Signed agreement",
                            "from": {"emailAddress": {"name": "Client", "address": "client@example.invalid"}},
                            "toRecipients": [],
                            "receivedDateTime": "2024-01-19T11:00:00Z",
                            "hasAttachments": False,
                            "internetMessageId": "<graph-shared-1@example.invalid>",
                            "categories": ["Matter-101"],
                        },
                        {
                            "id": "msg-no-tag",
                            "subject": "Other",
                            "from": {"emailAddress": {"name": "Client", "address": "client@example.invalid"}},
                            "toRecipients": [],
                            "receivedDateTime": "2024-01-19T10:00:00Z",
                            "hasAttachments": False,
                            "internetMessageId": "<graph-shared-2@example.invalid>",
                            "categories": ["Personal"],
                        },
                    ]
                }
            ).encode("utf-8")
        )

    # 1. Folder list uses the shared mailbox and includes child folders
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        fl = client.get(f"/api/correspondence/accounts/{acc.id}/folders")
    assert fl.status_code == 200, fl.content
    folders = {f["id"]: f for f in fl.json()["folders"]}
    assert folders["Inbox"]["shared"] is True
    assert folders["Inbox"]["allowed"] is True
    assert folders["folder-child-1"]["path"] == "Inbox/Disputes"
    assert folders["folder-child-1"]["allowed"] is True
    assert folders["Archive"]["allowed"] is False
    assert any(SHARED_GRAPH + "mailFolders?" in u for u in urls_seen)

    # 2. Preview reads headers and applies category filters before showing the result.
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        prev = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "Inbox"},
            format="json",
        )
    assert prev.status_code == 200, prev.content
    assert [m["remote_id"] for m in prev.json()["messages"]] == ["msg-ok"]
    assert prev.json()["messages"][0]["tags"] == ["Matter-101"]
    assert not any("$filter" in u for u in urls_seen)

    # 3. Import enforces category server-side and applies ItemTag
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        imp = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": ["msg-ok", "msg-no-tag"]},
            format="json",
        )
    assert imp.status_code == 200, imp.content
    idata = imp.json()
    assert [r["remote_id"] for r in idata["imported"]] == ["msg-ok"]
    assert [r["remote_id"] for r in idata["filtered_out"]] == ["msg-no-tag"]
    assert any(SHARED_GRAPH + "mailFolders/Inbox/messages/msg-ok/$value" in u for u in urls_seen)
    assert not any("/messages/msg-no-tag/$value" in u for u in urls_seen)
    ev = EvidenceItem.objects.get(label=idata["imported"][0]["label"])
    assert list(ItemTag.objects.filter(item=ev).values_list("tag__name", flat=True)) == ["Matter-101"]

    # 4. Human-readable nested path "Inbox/Disputes" resolves to folder-child-1 and passes allowed_folders
    acc.allowed_folders = ["Inbox/Disputes"]
    acc.save(update_fields=["allowed_folders"])
    urls_seen.clear()
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        nested_prev = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "Inbox/Disputes"},
            format="json",
        )
    assert nested_prev.status_code == 200, nested_prev.content
    assert any("/mailFolders/folder-child-1/messages?" in u for u in urls_seen)


def test_archive_only_never_refetches_even_after_local_deletion(client, user, monkeypatch):
    monkeypatch.setenv("TEST_ARCHIVE_TOKEN", "oauth-archive-token")
    acc = MailAccount.objects.create(
        name="Archive-only Graph",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        proceeding=Proceeding.objects.get(code="C1"),
        host="graph.microsoft.com",
        username="counsel@example.invalid",
        secret_env_var="TEST_ARCHIVE_TOKEN",
        allowed_folders=["Inbox"],
        default_folder="Inbox",
        created_by=user,
    )
    raw_mime = (
        b"From: Sender <s@example.invalid>\r\n"
        b"To: Counsel <counsel@example.invalid>\r\n"
        b"Subject: Archive once\r\n"
        b"Date: Sun, 21 Jan 2024 12:00:00 +0000\r\n"
        b"Message-ID: <archive-once-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nDo not refetch me.\r\n"
    )
    fetch_count = {"value": 0}

    def fake_urlopen(req, timeout=30):
        assert req.get_method() == "GET"
        if "/$value" in req.full_url:
            fetch_count["value"] += 1
            return FakeHTTPResponse(raw_mime)
        if "/messages/graph-id-1?" in req.full_url:
            return FakeHTTPResponse(json.dumps({"id": "graph-id-1", "categories": []}).encode("utf-8"))
        return FakeHTTPResponse(
            json.dumps(
                {
                    "value": [
                        {
                            "id": "graph-id-1",
                            "subject": "Archive once",
                            "from": {"emailAddress": {"name": "Sender", "address": "s@example.invalid"}},
                            "toRecipients": [],
                            "receivedDateTime": "2024-01-21T12:00:00Z",
                            "hasAttachments": False,
                            "internetMessageId": "<archive-once-1@example.invalid>",
                            "categories": [],
                        }
                    ]
                }
            ).encode("utf-8")
        )

    # 1. Initial archive import succeeds and records MailArchivedMessage
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        imp1 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": ["graph-id-1"]},
            format="json",
        )
    assert imp1.status_code == 200, imp1.content
    assert len(imp1.json()["imported"]) == 1
    assert fetch_count["value"] == 1
    assert MailArchivedMessage.objects.filter(account=acc, remote_id="graph-id-1").count() == 1

    # 2. Delete the local correspondence & occurrence records in the app
    msg = EmailMessage.objects.get()
    corr = msg.correspondence
    ev_item = corr.evidence_item
    SourceMessageOccurrence.objects.filter(acquisition__evidence_item=ev_item).delete()
    msg.delete()
    corr.delete()
    assert Correspondence.objects.count() == 0
    # Ledger tombstone remains intact
    assert MailArchivedMessage.objects.filter(account=acc, remote_id="graph-id-1").count() == 1

    # 3. Preview marks it already_archived and hide_archived=True hides it
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        prev_all = client.post(f"/api/correspondence/accounts/{acc.id}/preview", {"folder": "Inbox"}, format="json")
        prev_hidden = client.post(
            f"/api/correspondence/accounts/{acc.id}/preview",
            {"folder": "Inbox", "hide_archived": True},
            format="json",
        )
    assert prev_all.status_code == 200
    assert prev_all.json()["messages"][0]["already_archived"] is True
    assert prev_hidden.status_code == 200
    assert prev_hidden.json()["messages"] == []
    assert prev_hidden.json()["archived_hidden_count"] == 1

    # 4. Attempting to re-import makes ZERO network calls and never recreates the deleted email
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=AssertionError("Must not contact server for archived message")):
        imp2 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": ["graph-id-1"]},
            format="json",
        )
    assert imp2.status_code == 200, imp2.content
    assert imp2.json()["imported"] == []
    assert len(imp2.json()["skipped"]) == 1
    assert imp2.json()["skipped"][0]["already_archived"] is True
    assert Correspondence.objects.count() == 0

    # 5. Even under a different remote_id (e.g. moved/reindexed), matching Message-ID prevents re-import
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        imp3 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": ["graph-id-moved"]},
            format="json",
        )
    assert imp3.status_code == 200, imp3.content
    assert imp3.json()["imported"] == []
    assert len(imp3.json()["skipped"]) == 1
    assert imp3.json()["skipped"][0]["already_archived"] is True
    assert Correspondence.objects.count() == 0
