"""Mail account settings, secrets and which accounts and folders sync."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import EmailMessage, MailAccount, MailSyncState, SourceMessageOccurrence

from .mail_fakes import FakeHTTPResponse

pytestmark = pytest.mark.django_db


def test_account_crud_and_secret_hygiene(client, monkeypatch):
    secret_val = "super-secret-app-password-xyz"
    monkeypatch.setenv("TEST_IMAP_PASS", secret_val)

    # Reject Gmail API kind (only IMAP + Microsoft Graph allowed)
    bad_kind = client.post(
        "/api/correspondence/accounts",
        {"name": "Gmail API", "kind": "gmail_api", "secret_env_var": "TEST_IMAP_PASS"},
        format="json",
    )
    assert bad_kind.status_code == 400

    # Reject raw password pasted into secret_env_var
    bad_env = client.post(
        "/api/correspondence/accounts",
        {"name": "Bad Env", "kind": "imap", "host": "imap.gmail.com", "secret_env_var": "my raw password!"},
        format="json",
    )
    assert bad_env.status_code == 400

    # Create valid IMAP account
    created = client.post(
        "/api/correspondence/accounts",
        {
            "name": "Gmail via IMAP",
            "kind": "imap",
            "host": "imap.gmail.com",
            "port": 993,
            "use_tls": True,
            "username": "alice@example.invalid",
            "secret_env_var": "TEST_IMAP_PASS",
            "custodian": "alice@example.invalid",
        },
        format="json",
    )
    assert created.status_code == 201, created.content
    acc = created.json()
    assert acc["kind"] == "imap"
    assert acc["secret_env_var"] == "TEST_IMAP_PASS"
    assert acc["secret_configured"] is True
    assert secret_val not in created.content.decode("utf-8")

    # List accounts never leaks secret
    listed = client.get("/api/correspondence/accounts")
    assert listed.status_code == 200
    assert len(listed.json()["results"]) == 1
    assert secret_val not in listed.content.decode("utf-8")

    # Delete account
    deleted = client.delete(f"/api/correspondence/accounts/{acc['id']}")
    assert deleted.status_code == 204
    assert MailAccount.objects.count() == 0


def test_missing_secret_env_var_returns_clean_400(client, user, monkeypatch):
    monkeypatch.delenv("MISSING_MAIL_SECRET_VAR", raising=False)
    acc = MailAccount.objects.create(
        name="Unconfigured Graph",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        proceeding=Proceeding.objects.get(code="C1"),
        host="graph.microsoft.com",
        username="user@example.invalid",
        secret_env_var="MISSING_MAIL_SECRET_VAR",
        allowed_folders=["Inbox"],
        created_by=user,
    )

    prev = client.post(f"/api/correspondence/accounts/{acc.id}/preview", {}, format="json")
    assert prev.status_code == 400
    assert "MISSING_MAIL_SECRET_VAR" in prev.json()["detail"]
    assert "Traceback" not in prev.content.decode("utf-8")

    imp = client.post(
        f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
        {"remote_ids": ["msg-1"]},
        format="json",
    )
    assert imp.status_code == 400
    assert "MISSING_MAIL_SECRET_VAR" in imp.json()["detail"]


def test_mail_account_test_and_sync_all_allowed_folders(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_SYNC_ALL", "tok-sync-all")
    acc = MailAccount.objects.create(
        name="Graph Sync All",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        proceeding=Proceeding.objects.get(code="C1"),
        secret_env_var="TEST_GRAPH_SYNC_ALL",
        default_folder="Inbox",
        allowed_folders=["Inbox", "id:Orders"],
        required_tags=["Case-101"],
        created_by=user,
    )
    raw = (
        b"From: Registry <reg@example.invalid>\r\n"
        b"To: Counsel <counsel@example.invalid>\r\n"
        b"Subject: Sync All Filing\r\n"
        b"Date: Tue, 23 Jan 2024 10:00:00 +0000\r\n"
        b"Message-ID: <sync-all-1@example.invalid>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nBody.\r\n"
    )

    def fake_urlopen(req, timeout=30):
        url = req.full_url
        if "/mailFolders?" in url:
            return FakeHTTPResponse(
                json.dumps(
                    {
                        "value": [
                            {"id": "Inbox", "displayName": "Inbox", "totalItemCount": 1, "childFolderCount": 0},
                            {"id": "Orders", "displayName": "Orders", "totalItemCount": 0, "childFolderCount": 0},
                        ]
                    }
                ).encode()
            )
        if "/mailFolders/Inbox/messages/delta?" in url:
            return FakeHTTPResponse(
                json.dumps(
                    {
                        "@odata.deltaLink": url,
                        "value": [
                            {
                                "id": "m-sync-1",
                                "subject": "Sync All Filing",
                                "from": {"emailAddress": {"name": "Registry", "address": "reg@example.invalid"}},
                                "toRecipients": [],
                                "receivedDateTime": "2024-01-23T10:00:00Z",
                                "hasAttachments": False,
                                "internetMessageId": "<sync-all-1@example.invalid>",
                                "categories": ["Case-101"],
                            }
                        ]
                    }
                ).encode()
            )
        if "/mailFolders/Orders/messages/delta?" in url:
            return FakeHTTPResponse(json.dumps({"value": [], "@odata.deltaLink": url}).encode())
        if "/messages/m-sync-1/$value" in url:
            return FakeHTTPResponse(raw)
        if "/messages/m-sync-1?" in url:
            return FakeHTTPResponse(json.dumps({"id": "m-sync-1", "categories": ["Case-101"]}).encode())
        raise AssertionError(f"Unexpected Graph URL: {url}")

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        t = client.post(f"/api/correspondence/accounts/{acc.id}/test", {}, format="json")
        s1 = client.post(f"/api/proceedings/C1/correspondence/accounts/{acc.id}/sync-all", {}, format="json")
        s2 = client.post(f"/api/proceedings/C1/correspondence/accounts/{acc.id}/sync-all", {}, format="json")

    assert t.status_code == 200, t.content
    assert t.json()["ok"] is True
    assert t.json()["folder_count"] == 2

    assert s1.status_code == 200, s1.content
    assert s1.json()["folders_synced"] == 2
    assert s1.json()["imported_count"] == 1

    # Second run skips already-archived message without re-importing
    assert s2.status_code == 200, s2.content
    assert s2.json()["imported_count"] == 0
    assert s2.json()["skipped_count"] == 1

    # Account list reports archived_count
    lst = client.get("/api/correspondence/accounts")
    row = next(r for r in lst.json()["results"] if r["id"] == acc.id)
    assert row["archived_count"] == 1

    # Archive ledger lists archived row with still_in_app=True, then False after local delete
    arch1 = client.get(f"/api/correspondence/accounts/{acc.id}/archived")
    assert arch1.status_code == 200, arch1.content
    assert arch1.json()["total"] == 1
    assert arch1.json()["items"][0]["still_in_app"] is True

    msg = EmailMessage.objects.get()
    corr = msg.correspondence
    ev_item = corr.evidence_item
    SourceMessageOccurrence.objects.filter(acquisition__evidence_item=ev_item).delete()
    msg.delete()
    corr.delete()

    arch2 = client.get(f"/api/correspondence/accounts/{acc.id}/archived?q=sync-all-1")
    assert arch2.status_code == 200, arch2.content
    assert arch2.json()["total"] == 1
    assert arch2.json()["items"][0]["still_in_app"] is False


def test_worker_sync_requires_explicit_opt_in_and_selected_folders(client, user):
    from caseorg_core.correspondence import jobs

    account = MailAccount.objects.create(
        name="Scheduled Graph", kind="microsoft_graph", created_by=user,
        graph_tokens="encrypted-token-placeholder", allowed_folders=["id:CaseFolder"],
    )
    link = "https://graph.microsoft.com/v1.0/me/mailFolders/CaseFolder/messages/delta?synthetic=1"
    with patch("caseorg_core.correspondence.connectors.graph.delta_page",
               return_value={"value": [], "@odata.deltaLink": link}) as delta:
        jobs.sync_graph_connections()
        delta.assert_not_called()
        url = f"/api/correspondence/accounts/{account.id}"
        assert client.patch(url, {"auto_sync": True}, format="json").status_code == 200
        jobs.sync_graph_connections()
        delta.assert_called_once()
        assert delta.call_args.kwargs["folder_id"] == "CaseFolder"
        assert MailSyncState.objects.get(account=account, folder="CaseFolder").delta_link == link
        assert client.patch(url, {"allowed_folders": []}, format="json").status_code == 200
        delta.reset_mock()
        jobs.sync_graph_connections()
        delta.assert_not_called()
