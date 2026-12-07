"""Read-only mail account connectors (IMAP + Microsoft Graph)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence, EmailMessage, MailAccount, MailSyncState, MimePart
from caseorg_core.documents.models import FamilyLink
from caseorg_core.extraction.models import ExtractionRun

pytestmark = pytest.mark.django_db


def _fake_address(name: bytes, mailbox: bytes, host: bytes):
    return SimpleNamespace(name=name, route=None, mailbox=mailbox, host=host)


def _fake_envelope(subject: bytes, from_addr, to_addr, dt: datetime, message_id: bytes):
    return SimpleNamespace(
        subject=subject,
        from_=[from_addr],
        to=[to_addr],
        cc=[],
        date=dt,
        message_id=message_id,
    )


class FakeIMAPClient:
    """In-memory mock of imapclient.IMAPClient enforcing read-only usage."""

    WRITE_METHODS = (
        "add_flags",
        "set_flags",
        "remove_flags",
        "delete_messages",
        "move",
        "copy",
        "append",
        "expunge",
        "create_folder",
        "delete_folder",
    )

    def __init__(self, messages: dict[int, dict], *, uidvalidity: int = 9001):
        self.messages = messages
        self.uidvalidity = uidvalidity
        self.calls: list[tuple] = []
        self.logged_out = False

    def login(self, username, password):
        self.calls.append(("login", username))
        return b"OK"

    def select_folder(self, folder, readonly=False):
        self.calls.append(("select_folder", folder, readonly))
        assert readonly is True, "IMAP connector MUST always open folders with readonly=True"
        return {b"UIDVALIDITY": self.uidvalidity, b"EXISTS": len(self.messages)}

    def search(self, criteria):
        self.calls.append(("search", list(criteria)))
        return sorted(self.messages.keys())

    def fetch(self, uids, parts):
        parts_list = list(parts)
        self.calls.append(("fetch", list(uids), parts_list))
        for p in parts_list:
            up = str(p).upper()
            assert up != "RFC822", "Must never fetch RFC822 (sets \\Seen)"
            assert up != "BODY[]", "Must use BODY.PEEK[] instead of BODY[]"
        out = {}
        for uid in uids:
            if uid in self.messages:
                row = dict(self.messages[uid])
                result = {}
                for p in parts_list:
                    up = str(p).upper()
                    if up == "ENVELOPE":
                        result[b"ENVELOPE"] = row["envelope"]
                    elif up == "RFC822.SIZE":
                        result[b"RFC822.SIZE"] = len(row["raw"])
                    elif up == "BODYSTRUCTURE":
                        result[b"BODYSTRUCTURE"] = row["bodystructure"]
                    elif up == "BODY.PEEK[]":
                        result[b"BODY[]"] = row["raw"]
                out[uid] = result
        return out

    def logout(self):
        self.logged_out = True
        return b"BYE"

    def __getattr__(self, name):
        if name in self.WRITE_METHODS:
            raise AssertionError(f"Read-only IMAP connector must never call {name}()")
        raise AttributeError(name)


class FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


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


def test_graph_readonly_preview_import_and_idempotency(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_TOKEN", "oauth-bearer-token-abc")
    acc = MailAccount.objects.create(
        name="Office 365",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        host="graph.microsoft.com",
        username="counsel@example.invalid",
        secret_env_var="TEST_GRAPH_TOKEN",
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

    with patch("caseorg_core.correspondence.connectors.graph.urllib.request.urlopen", side_effect=fake_urlopen):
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

    # Import into C1
    with patch("caseorg_core.correspondence.connectors.graph.urllib.request.urlopen", side_effect=fake_urlopen):
        imp = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": [long_graph_id]},
            format="json",
        )
    assert imp.status_code == 200, imp.content
    idata = imp.json()
    assert len(idata["imported"]) == 1
    assert len(idata["imported"][0]["request_id"]) <= 64
    assert requests_seen[-1][1].endswith(f"/me/messages/{long_graph_id}/$value")
    assert Correspondence.objects.count() == 1
    msg = EmailMessage.objects.get()
    assert msg.correspondence.subject == "Disclosure letter"
    run = ExtractionRun.objects.filter(version=msg.native_version, status=ExtractionRun.Status.READY).first()
    assert run is not None and run.rendition_id is not None

    # Repeat import is idempotent
    with patch("caseorg_core.correspondence.connectors.graph.urllib.request.urlopen", side_effect=fake_urlopen):
        imp2 = client.post(
            f"/api/proceedings/C1/correspondence/accounts/{acc.id}/import",
            {"folder": "Inbox", "remote_ids": [long_graph_id]},
            format="json",
        )
    assert imp2.status_code == 200
    assert imp2.json()["imported"] == []
    assert len(imp2.json()["skipped"]) == 1
    assert Correspondence.objects.count() == 1


def test_missing_secret_env_var_returns_clean_400(client, user, monkeypatch):
    monkeypatch.delenv("MISSING_MAIL_SECRET_VAR", raising=False)
    acc = MailAccount.objects.create(
        name="Unconfigured Graph",
        kind=MailAccount.Kind.MICROSOFT_GRAPH,
        host="graph.microsoft.com",
        username="user@example.invalid",
        secret_env_var="MISSING_MAIL_SECRET_VAR",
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
