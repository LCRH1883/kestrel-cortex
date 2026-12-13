"""Read-only mail account connectors (IMAP + Microsoft Graph)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.cases.models import Proceeding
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
from caseorg_core.documents.models import Acquisition, CaseEvidence, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import ItemTag

pytestmark = pytest.mark.django_db

SHARED_MAILBOX = "shared-team@example.invalid"
SHARED_GRAPH = "https://graph.microsoft.com/v1.0/users/shared-team%40example.invalid/"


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

    def __init__(
        self,
        messages: dict[int, dict],
        *,
        uidvalidity: int = 9001,
        folders: list[tuple] | None = None,
        namespaces: tuple | None = None,
        capabilities: tuple[bytes, ...] = (),
    ):
        self.messages = messages
        self.uidvalidity = uidvalidity
        self.folders = folders or [
            ((b"\\HasNoChildren",), b"/", "INBOX"),
            ((b"\\HasNoChildren",), b"/", "Shared/CaseA"),
            ((b"\\HasNoChildren",), b"/", "Archive"),
        ]
        self.namespaces = namespaces or ((("", "/"),), (), (("Shared/", "/"),))
        self.capabilities = {c.upper() for c in capabilities}
        self.calls: list[tuple] = []
        self.logged_out = False

    def has_capability(self, cap):
        key = cap.upper() if isinstance(cap, bytes) else str(cap).encode("ascii").upper()
        return key in self.capabilities

    def login(self, username, password):
        self.calls.append(("login", username))
        return b"OK"

    def namespace(self):
        self.calls.append(("namespace",))
        return self.namespaces

    def list_folders(self):
        self.calls.append(("list_folders",))
        return list(self.folders)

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
                    elif up == "FLAGS":
                        result[b"FLAGS"] = tuple(row.get("flags", ()))
                        if "gm_labels" in row:
                            result[b"X-GM-LABELS"] = tuple(row["gm_labels"])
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

    # 1. Folder list uses /users/{shared_mailbox}/mailFolders and includes child folders
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen):
        fl = client.get(f"/api/correspondence/accounts/{acc.id}/folders")
    assert fl.status_code == 200, fl.content
    folders = {f["id"]: f for f in fl.json()["folders"]}
    assert folders["Inbox"]["shared"] is True
    assert folders["Inbox"]["allowed"] is True
    assert folders["folder-child-1"]["path"] == "Inbox/Disputes"
    assert folders["folder-child-1"]["allowed"] is True
    assert folders["Archive"]["allowed"] is False
    assert any("/users/shared-team%40example.invalid/mailFolders?" in u for u in urls_seen)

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
    assert any("/users/shared-team%40example.invalid/mailFolders/Inbox/messages/msg-ok/$value" in u for u in urls_seen)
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


def test_graph_pages_resume_and_only_selected_personal_and_shared_folders_sync(client, user, monkeypatch):
    monkeypatch.setenv("TEST_SCOPED_GRAPH", "synthetic-token")
    personal = MailAccount.objects.create(name="Personal", kind="microsoft_graph",
                                         secret_env_var="TEST_SCOPED_GRAPH", created_by=user)
    shared = MailAccount.objects.create(name="Shared", kind="microsoft_graph",
                                       secret_env_var="TEST_SCOPED_GRAPH", created_by=user,
                                       shared_mailbox=SHARED_MAILBOX, allowed_folders=["id:SelectedShared"])
    personal_url = f"/api/correspondence/accounts/{personal.id}"
    shared_url = f"/api/correspondence/accounts/{shared.id}"
    graph = "https://graph.microsoft.com/v1.0"
    selected = f"{graph}/me/mailFolders/SelectedPersonal/messages"
    shared_selected = f"{SHARED_GRAPH}mailFolders/SelectedShared/messages"
    downloaded = []
    tried_second_page = False

    def fake_urlopen(req, timeout=30):
        nonlocal tried_second_page
        url = req.full_url
        assert req.get_method() == "GET"
        if url.endswith("/private-message/$value") and url.startswith(selected + "/"):
            raise HTTPError(url, 404, "Outside selected folder", {}, None)
        if url.startswith(selected + "/delta?") or url.startswith(shared_selected + "/delta?"):
            base, _, query = url.partition("?")
            if query == "page=done":
                payload = {"value": [{"id": "0", "@removed": {"reason": "deleted"}}],
                           "@odata.deltaLink": url}
            elif base.startswith(shared_selected):
                payload = {"value": [{"id": "shared"}], "@odata.deltaLink": f"{base}?page=done"}
            else:
                if query == "page=2" and not tried_second_page:
                    tried_second_page = True
                    raise HTTPError(url, 503, "Interrupted", {}, None)
                start = 100 if query == "page=2" else 200 if query == "page=3" else 0
                payload = {"value": [{"id": str(i)} for i in range(start, min(start + 100, 205))]}
                if start < 200:
                    payload["@odata.nextLink"] = f"{base}?page={start // 100 + 2}"
                else:
                    payload["@odata.deltaLink"] = f"{base}?page=done"
            return FakeHTTPResponse(json.dumps(payload).encode())
        if url.endswith("/$value") and (url.startswith(selected + "/") or url.startswith(shared_selected + "/")):
            message_id = url.split("/")[-2]
            downloaded.append(message_id)
            mime = f"From: test@example.invalid\r\nSubject: Test {message_id}\r\n"
            mime += f"Message-ID: <{message_id}@example.invalid>\r\n\r\nTest body.\r\n"
            return FakeHTTPResponse(mime.encode())
        raise AssertionError(f"Unexpected Graph endpoint: {url}")

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fake_urlopen) as graph_call, patch(
        "caseorg_core.correspondence.services.pdf_render.build_email_pdf", return_value=(None, [])
    ):
        response = client.post(f"{personal_url}/sync-all", {}, format="json")
        assert response.status_code == 200 and response.json()["folders_synced"] == 0
        graph_call.assert_not_called()

        personal.allowed_folders = ["id:SelectedPersonal"]
        personal.auto_apply_tags = False
        personal.save(update_fields=["allowed_folders", "auto_apply_tags"])
        shared.auto_apply_tags = False
        shared.save(update_fields=["auto_apply_tags"])

        wrong_mailbox = client.post(f"{shared_url}/sync-all", {"shared_mailbox": ""}, format="json")
        wrong_folder = client.post(f"{personal_url}/import", {"folder": "Inbox", "remote_ids": ["private-message"]},
                                   format="json")
        assert all(response.status_code == 400 for response in (wrong_mailbox, wrong_folder))
        graph_call.assert_not_called()

        forged = client.post(f"{personal_url}/import",
                             {"folder": "id:SelectedPersonal", "remote_ids": ["private-message"]}, format="json")
        assert forged.status_code == 404
        assert downloaded == []

        first = client.post(f"{personal_url}/sync-all", {}, format="json").json()
        assert first["imported_count"] == 100 and first["error_count"] == 1
        resumed = client.post(f"{personal_url}/sync-all", {}, format="json").json()
        assert resumed["imported_count"] == 105 and resumed["error_count"] == 0
        assert client.post(f"{personal_url}/sync-all", {}, format="json").json()["imported_count"] == 0
        assert client.post(f"{shared_url}/sync-all", {}, format="json").json()["imported_count"] == 1

        personal.allowed_folders = []
        personal.save(update_fields=["allowed_folders"])
        graph_call.reset_mock()
        assert client.post(f"{personal_url}/sync-all", {}, format="json").json()["folders_synced"] == 0
        graph_call.assert_not_called()

    assert downloaded == [str(i) for i in range(205)] + ["shared"]

    assert MailArchivedMessage.objects.count() == 206
    assert Correspondence.objects.filter(evidence_item__area="correspondence").count() == 206
    c1_mail = "/api/proceedings/C1/correspondence"
    c2_mail = "/api/proceedings/C2/correspondence"
    assert client.get(c1_mail).json()["results"] == []
    assert client.get(c2_mail).json()["results"] == []

    evidence_upload = client.post("/api/imports/mail-files", {
        "files": SimpleUploadedFile("evidence.eml", fixtures.email_b()), "destination": "evidence",
    }, format="multipart")
    assert evidence_upload.status_code == 200, evidence_upload.content
    uploaded_label = evidence_upload.json()["results"][0]["label"]
    inbox = "/api/inbox?no_case=1&correspondence=1"
    rows = client.get(inbox).json()["results"]
    # Mail is correspondence even when an evidence copy is asked for: with no case it waits in the inbox.
    assert len(rows) == 207 and uploaded_label in {row["label"] for row in rows}
    row = next(row for row in rows if row["title"] == "Email: Test shared")
    assignment = {"ids": [row["id"]], "action": "assign", "proceeding": "C2"}
    dry_run = client.post("/api/inbox/bulk?dry_run=1", assignment, format="json")
    assert dry_run.status_code == 200 and dry_run.json()["count"] == 1
    assert client.get(c2_mail).json()["results"] == []
    assigned = client.post("/api/inbox/bulk", assignment, format="json")
    assert assigned.status_code == 200 and assigned.json()["count"] == 1
    assert CaseEvidence.objects.get(proceeding__code="C2", evidence_item__label=row["label"]).placed_in == "correspondence"
    assert client.get(c1_mail).json()["results"] == []
    assert [item["label"] for item in client.get(c2_mail).json()["results"]] == [row["label"]]
    assert row["label"] not in {item["label"] for item in client.get(inbox).json()["results"]}


def test_background_outlook_sync_publishes_each_page_to_the_unassigned_inbox(client, user, monkeypatch):
    from django_q.models import OrmQ
    from django_q.signing import SignedPackage
    from caseorg_core.correspondence import jobs

    monkeypatch.setenv("TEST_SCOPED_GRAPH", "synthetic-token")
    mailbox = SHARED_MAILBOX
    account = MailAccount.objects.create(
        name="Shared", kind="microsoft_graph", shared_mailbox=mailbox, created_by=user,
        secret_env_var="TEST_SCOPED_GRAPH", allowed_folders=["id:Projects", "id:Sent"], auto_apply_tags=False,
    )
    base = f"{SHARED_GRAPH}mailFolders"
    downloaded = []

    def request(req, timeout=30):
        url = req.full_url
        assert req.get_method() == "GET"
        assert url.startswith((f"{base}/Projects/messages/", f"{base}/Sent/messages/"))
        path, _, query = url.partition("?")
        if path.endswith("/delta"):
            if "/Sent/" in path:
                payload = {"value": [{"id": "sent"}, {"id": "first"}], "@odata.deltaLink": f"{path}?token=sent"}
            elif query == "page=2":
                payload = {"value": [{"id": "second"}], "@odata.deltaLink": f"{path}?token=projects"}
            else:
                payload = {"value": [{"id": "first"}], "@odata.nextLink": f"{path}?page=2"}
            return FakeHTTPResponse(json.dumps(payload).encode())
        assert path.endswith("/$value")
        identity = path.split("/")[-2]
        downloaded.append(identity)
        return FakeHTTPResponse(
            f"From: test@example.invalid\r\nSubject: {identity}\r\nMessage-ID: <{identity}@example.invalid>\r\n\r\nBody".encode(),
        )

    start_url = f"/api/correspondence/accounts/{account.id}/sync"
    status_url = "/api/correspondence/sync-runs"
    inbox_url = "/api/inbox?correspondence=1&no_case=1"

    def queued_steps():
        return [
            tuple(task["args"])
            for payload in OrmQ.objects.order_by("id").values_list("payload", flat=True)
            if (task := SignedPackage.loads(payload))["func"] == "caseorg_core.correspondence.jobs.run_graph_sync_page"
        ]

    with patch(
        "caseorg_core.correspondence.connectors.graph.urlopen", side_effect=request,
    ) as graph_call, patch("caseorg_core.correspondence.services.pdf_render.build_email_pdf", return_value=(None, [])):
        response = client.post(start_url, {"shared_mailbox": mailbox}, format="json")
        assert response.status_code == 202, response.content
        run_id = response.json()["id"]
        assert client.post(start_url, {}, format="json").json()["id"] == run_id
        assert client.post(start_url, {"shared_mailbox": "other@example.invalid"}, format="json").status_code == 400
        assert queued_steps() == [(run_id, 0)]
        graph_call.assert_not_called()

        jobs.run_graph_sync_page(run_id, 0)
        first_page = client.get(status_url).json()["results"][0]
        assert first_page["status"] == "running" and first_page["imported_count"] == 1
        assert first_page["folders_done"] == 0
        assert client.get(inbox_url).json()["total"] == 1
        jobs.run_graph_sync_page(run_id, 0)  # A duplicate delivery must not advance the cursor.
        assert downloaded == ["first"]

        account.allowed_folders.append("id:AddedWhileSyncing")
        account.save(update_fields=["allowed_folders"])
        jobs.run_graph_sync_page(run_id, 1)
        jobs.run_graph_sync_page(run_id, 2)

    completed = client.get(status_url).json()["results"][0]
    assert completed["status"] == "complete" and completed["folders_done"] == 2
    assert completed["imported_count"] == 3
    assert completed["skipped_count"] == 1
    assert downloaded == ["first", "second", "sent"]
    assert queued_steps() == [(run_id, 0), (run_id, 1), (run_id, 2)]
    assert client.get(inbox_url).json()["total"] == 3
    assert account.archived_messages.filter(remote_id="first").values("folder").distinct().count() == 2


def test_outlook_folder_browsing_and_multiple_case_assignments(client, user, monkeypatch):
    from django.core.cache import cache
    from caseorg_core.correspondence.connectors.sync import _state_folder
    from caseorg_core.documents.models import UseGrant

    mailbox = SHARED_MAILBOX
    monkeypatch.setenv("TEST_SCOPED_GRAPH", "synthetic-token")
    account = MailAccount.objects.create(
        name="Shared", kind="microsoft_graph", shared_mailbox=mailbox, created_by=user,
        secret_env_var="TEST_SCOPED_GRAPH", allowed_folders=["id:in-id", "id:sub-id"],
    )
    inbox_key, nested_key = (_state_folder(mailbox, identity) for identity in ("in-id", "sub-id"))

    def upload(name, data, destination):
        response = client.post("/api/imports/mail-files", {
            "files": SimpleUploadedFile(name, data), "destination": destination,
        }, format="multipart")
        assert response.status_code == 200, response.content
        return response.json()["results"][0]["label"]

    email = upload("message.eml", fixtures.email_b(), "correspondence")
    # An evidence file (never an email: mail is always correspondence) archived under the folder is not counted.
    exhibit = client.post("/api/imports", {"file": SimpleUploadedFile("exhibit.md", b"# Synthetic exhibit"),
                                           "request_id": "exhibit-1"}, format="multipart")
    assert exhibit.status_code == 201 and exhibit.json()["area"] == "", exhibit.content
    evidence = exhibit.json()["label"]
    MailArchivedMessage.objects.bulk_create([
        MailArchivedMessage(account=account, folder=inbox_key, remote_id="copy-1", evidence_label=email),
        MailArchivedMessage(account=account, folder=inbox_key, remote_id="copy-2", evidence_label=email),
        MailArchivedMessage(account=account, folder=nested_key, remote_id="copy-3", evidence_label=email),
        MailArchivedMessage(account=account, folder=nested_key, remote_id="outside", evidence_label=evidence),
    ])

    def request(req, timeout=30):
        url = req.full_url
        assert url.startswith(f"{SHARED_GRAPH}mailFolders")
        folders = ([{"id": "sub-id", "displayName": "Projects"}] if "/childFolders?" in url
                   else [{"id": "in-id", "displayName": "Inbox", "childFolderCount": 1}])
        return FakeHTTPResponse(json.dumps({"value": folders}).encode())

    cache.delete(f"outlook-inbox-folder-paths:{account.pk}")
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=request) as graph_call:
        found = client.get("/api/correspondence/inbox-folders?no_case=1").json()["results"][0]["folders"]
        assert [(folder["path"], folder["count"]) for folder in found] == [("Inbox", 1), ("Inbox/Projects", 1)]
        assert graph_call.call_count == 2
        client.get("/api/correspondence/inbox-folders?no_case=1")
        assert graph_call.call_count == 2
    account.refresh_from_db()
    assert account.folder_paths[nested_key] == "Inbox/Projects"

    general = {"correspondence": 1}
    folder = {**general, "mail_account": account.pk, "mail_folder": nested_key}
    assert [row["label"] for row in client.get("/api/inbox", general).json()["results"]] == [email]
    messages = client.get("/api/inbox", folder).json()["results"]
    assert [row["label"] for row in messages] == [email]
    row_id = messages[0]["id"]
    preview = client.get(f"/api/correspondence/inbox-messages/{row_id}")
    assert preview.status_code == 200, preview.content
    assert "revised drawing this week" in preview.json()["body"]
    evidence_id = Acquisition.objects.filter(evidence_item__label=evidence).first().id
    assert client.get(f"/api/correspondence/inbox-messages/{evidence_id}").status_code == 404

    assignment = {"ids": [row_id], "action": "assign", "proceedings": ["C1", "C2"]}
    preview = client.post("/api/inbox/bulk?dry_run=1", assignment, format="json")
    assert preview.status_code == 200, preview.content
    assert [case["proceeding"] for case in preview.json()["cases"]] == ["C1", "C2"]
    assert not UseGrant.objects.filter(acquisition_id=row_id).exists()
    missing = {**assignment, "proceedings": ["C1", "missing"]}
    assert client.post("/api/inbox/bulk", missing, format="json").status_code == 404
    assert not UseGrant.objects.filter(acquisition_id=row_id).exists()

    assert client.post("/api/inbox/bulk", assignment, format="json").status_code == 200
    for code in ("C1", "C2"):
        rows = client.get(f"/api/proceedings/{code}/correspondence").json()["results"]
        assert [row["label"] for row in rows] == [email]
    assert client.get("/api/proceedings/C3/correspondence").json()["results"] == []
    assert client.get("/api/inbox", {**folder, "no_case": 1}).json()["results"] == []
    for scope in (general, folder):
        assert [row["label"] for row in client.get("/api/inbox", scope).json()["results"]] == [email]
    found = client.get("/api/correspondence/inbox-folders").json()["results"][0]["folders"]
    assert [(item["path"], item["count"]) for item in found] == [("Inbox", 1), ("Inbox/Projects", 1)]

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


def test_delegated_graph_sign_in_and_refresh_use_encrypted_local_credentials(client, user, monkeypatch):
    from cryptography.fernet import Fernet
    from caseorg_core.correspondence.connectors import graph_oauth

    monkeypatch.setenv("CORRESPONDENCE_GRAPH_TOKEN_KEY", Fernet.generate_key().decode())
    created = client.post("/api/correspondence/accounts", {
        "name": "Shared account", "kind": "microsoft_graph", "proceeding": "C1",
        "client_id": "00000000-0000-0000-0000-000000000001", "shared_mailbox": SHARED_MAILBOX,
    }, format="json")
    assert created.status_code == 201, created.content
    account_id = created.json()["id"]
    url = f"/api/correspondence/accounts/{account_id}/graph-sign-in"
    clock = datetime(2024, 1, 23, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(graph_oauth, "time", SimpleNamespace(time=lambda: clock))

    scopes = ["Mail.Read.Shared", "User.Read"]

    class MicrosoftClient:
        def __init__(self, client_id, *, token_cache, **options):
            self.cache = token_cache

        def initiate_device_flow(self, *, scopes):
            assert scopes == ["Mail.Read.Shared", "User.Read"]
            return {"device_code": "device-secret", "user_code": "ABCD1234", "expires_at": clock + 900, "interval": 5}

        def acquire_token_by_device_flow(self, flow, *, exit_condition):
            assert flow["device_code"] == "device-secret" and exit_condition(flow)
            self.cache.deserialize('{"synthetic": "sdk-token-cache"}')
            return {"access_token": "synthetic-access", "expires_in": 120}

        def get_accounts(self):
            assert json.loads(self.cache.serialize())["synthetic"] == "sdk-token-cache"
            return [{"home_account_id": "synthetic-user"}]

        def acquire_token_silent(self, scopes, identity):
            assert scopes == ["Mail.Read.Shared", "User.Read"]
            assert identity["home_account_id"] == "synthetic-user"
            self.cache.deserialize('{"synthetic": "rotated-sdk-cache"}')
            return {"access_token": "rotated-access", "expires_in": 3600}

        def acquire_token_by_refresh_token(self, token, requested_scopes):
            assert token == "old-refresh" and requested_scopes == scopes
            self.cache.deserialize('{"synthetic": "sdk-token-cache"}')
            return {"access_token": "migrated-access", "expires_in": 120}

    monkeypatch.setattr(graph_oauth.msal, "PublicClientApplication", MicrosoftClient)
    with patch("caseorg_core.correspondence.connectors.graph._graph_get_json", return_value={"id": "synthetic-user"}):
        start = client.post(url, {"action": "start"}, format="json")
        assert start.status_code == 200, start.content
        assert start.json()["user_code"] == "ABCD1234"
        assert "device-secret" not in start.content.decode()
        early = client.post(url, {"action": "complete"}, format="json")
        assert early.json() == {"connected": False}
        clock += 6
        connected = client.post(url, {"action": "complete"}, format="json")
        assert connected.json() == {"connected": True}

    account = MailAccount.objects.get(pk=account_id)
    assert account.graph_identity == "synthetic-user"
    assert "synthetic-access" not in account.graph_tokens and "sdk-token-cache" not in account.graph_tokens
    assert graph_oauth.access_token(account) == "synthetic-access"
    clock += 121
    assert graph_oauth.access_token(account) == "rotated-access"
    account.refresh_from_db()
    assert json.loads(graph_oauth.unseal(account.graph_tokens)["msal_cache"])["synthetic"] == "rotated-sdk-cache"
    assert "graph_tokens" not in client.get("/api/correspondence/accounts").json()["results"][0]

    account.graph_tokens = graph_oauth.seal({"access": "old-access", "refresh": "old-refresh", "expires": clock - 1})
    account.save(update_fields=["graph_tokens"])
    with patch("caseorg_core.correspondence.connectors.graph._graph_get_json", return_value={"id": "synthetic-user"}):
        assert graph_oauth.access_token(account) == "migrated-access"
    assert "refresh" not in graph_oauth.unseal(account.graph_tokens)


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



def test_graph_preview_counts_matches_after_category_and_archive_filters(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_PREVIEW_PAGES", "synthetic-token")
    account = MailAccount.objects.create(
        name="Preview paging", kind=MailAccount.Kind.MICROSOFT_GRAPH,
        secret_env_var="TEST_GRAPH_PREVIEW_PAGES", created_by=user,
        allowed_folders=["id:Selected"], required_tags=["Case"],
    )
    MailArchivedMessage.objects.create(account=account, folder="Selected", remote_id="archived")
    endpoint = "https://graph.microsoft.com/v1.0/me/mailFolders/Selected/messages"
    later = f"{endpoint}?$skiptoken=next"

    def graph_page(request, timeout=30):
        assert request.full_url.startswith(f"{endpoint}?"), request.full_url
        if request.full_url == later:
            return FakeHTTPResponse(json.dumps({
                "value": [{"id": "match", "categories": ["case", "REVIEW"]}],
            }).encode())
        assert "$filter" not in request.full_url
        return FakeHTTPResponse(json.dumps({
            "value": [
                {"id": "wrong-category", "categories": ["Review"]},
                {"id": "archived", "categories": ["Case", "Review"]},
            ],
            "@odata.nextLink": later,
        }).encode())

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=graph_page) as request:
        response = client.post(f"/api/correspondence/accounts/{account.pk}/preview", {
            "folder": "id:Selected", "tags": ["Review"], "hide_archived": True, "limit": 1,
        }, format="json")

    assert response.status_code == 200, response.content
    assert request.call_count == 2
    assert response.json()["archived_hidden_count"] == 1
    assert [row["remote_id"] for row in response.json()["messages"]] == ["match"]



def test_graph_search_reaches_older_body_matches_and_can_continue_preview(client, user, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_FULL_SEARCH", "synthetic-token")
    account = MailAccount.objects.create(
        name="Folder search", kind=MailAccount.Kind.MICROSOFT_GRAPH,
        secret_env_var="TEST_GRAPH_FULL_SEARCH", created_by=user, allowed_folders=["id:Selected"],
    )
    graph_folder = "https://graph.microsoft.com/v1.0/me/mailFolders/Selected/messages"
    api = f"/api/correspondence/accounts/{account.pk}/preview"
    request = {"folder": "id:Selected", "query": "exact phrase", "limit": 1}

    def graph_page(req, timeout=30):
        url = req.full_url
        assert req.get_method() == "GET" and url.startswith(f"{graph_folder}?")
        assert "$search" not in url
        page = int(url.rsplit("page=", 1)[-1]) if "page=" in url else 1
        if page < 12:
            payload = {"value": [{"id": f"no-match-{page}", "subject": "Other message"}],
                       "@odata.nextLink": f"{graph_folder}?page={page + 1}"}
        else:
            body = {"contentType": "html", "content": "<p>" + "background " * 100 + "exact phrase</p>"}
            payload = {"value": [{"id": "body-match", "body": body}, {"id": "subject-match", "subject": "Exact phrase"}]}
        return FakeHTTPResponse(json.dumps(payload).encode())

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=graph_page) as graph_call:
        first = client.post(api, request, format="json")
        assert first.status_code == 200, first.content
        assert graph_call.call_count == 12
        assert [row["remote_id"] for row in first.json()["messages"]] == ["body-match"]
        assert ",body" in graph_call.call_args_list[0].args[0].full_url
        assert "body" not in first.json()["messages"][0]
        cursor = first.json()["next_cursor"]
        assert cursor
        next_page = client.post(api, {**request, "cursor": cursor}, format="json")
        assert [row["remote_id"] for row in next_page.json()["messages"]] == ["subject-match"]
        assert next_page.json()["next_cursor"] == ""
        assert graph_call.call_count == 13
        invalid = client.post(api, {**request, "cursor": cursor, "query": "different"}, format="json")
        assert invalid.status_code == 400
        assert graph_call.call_count == 13


def test_graph_client_secret_connects_to_the_named_mailbox_and_is_write_only(client, user, monkeypatch):
    from cryptography.fernet import Fernet
    from caseorg_core.correspondence.connectors import graph_oauth

    monkeypatch.setenv("CORRESPONDENCE_GRAPH_TOKEN_KEY", Fernet.generate_key().decode())
    credentials = {
        "name": "Application mailbox",
        "kind": "microsoft_graph",
        "tenant_id": "10000000-0000-0000-0000-000000000001",
        "client_id": "20000000-0000-0000-0000-000000000002",
        "client_secret": "synthetic-secret-value",
        "shared_mailbox": SHARED_MAILBOX,
        "allowed_folders": ["id:CaseFolder"],
    }
    without_mailbox = client.post("/api/correspondence/accounts", {**credentials, "shared_mailbox": ""}, format="json")
    assert without_mailbox.status_code == 400
    assert not MailAccount.objects.exists()
    created = client.post("/api/correspondence/accounts", credentials, format="json")
    assert created.status_code == 201, created.content
    account_id = created.json()["id"]
    account = MailAccount.objects.get(pk=account_id)
    assert account.graph_client_secret != credentials["client_secret"]
    assert graph_oauth.unseal(account.graph_client_secret)["client_secret"] == credentials["client_secret"]
    assert account.graph_tokens == ""
    assert created.json()["client_secret_configured"] is True
    assert "client_secret" not in created.json() and credentials["client_secret"] not in created.content.decode()

    expected_secret = credentials["client_secret"]
    token_requests = []
    mailbox = SHARED_GRAPH.rstrip("/")

    class MicrosoftApplication:
        def __init__(self, client_id, *, authority, client_credential, **options):
            assert client_id == credentials["client_id"]
            assert authority == f"https://login.microsoftonline.com/{credentials['tenant_id']}"
            assert client_credential == expected_secret

        def acquire_token_for_client(self, *, scopes):
            assert scopes == ["https://graph.microsoft.com/.default"]
            token_requests.append(scopes)
            return {"access_token": "synthetic-token", "expires_in": 3600}

    monkeypatch.setattr(graph_oauth.msal, "ConfidentialClientApplication", MicrosoftApplication)

    def request(req, timeout=30):
        url = req.full_url
        assert req.get_method() == "GET"
        assert req.get_header("Authorization") == "Bearer synthetic-token"
        if url.startswith(f"{mailbox}/mailFolders?"):
            return FakeHTTPResponse(b'{"value":[{"id":"CaseFolder","displayName":"Case"}]}')
        assert url.startswith(f"{mailbox}/mailFolders/CaseFolder/messages?")
        return FakeHTTPResponse(b'{"value":[{"id":"synthetic-shared-message"}]}')

    account_endpoint = f"/api/correspondence/accounts/{account_id}"
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=request):
        tested = client.post(f"{account_endpoint}/test", {}, format="json")
        assert tested.status_code == 200, tested.content
        assert tested.json()["shared_folder_count"] == 1
        preview = client.post(f"{account_endpoint}/preview", {"folder": "id:CaseFolder"}, format="json")
        assert [row["remote_id"] for row in preview.json()["messages"]] == ["synthetic-shared-message"]
        assert len(token_requests) == 1
        assert client.post(f"{account_endpoint}/graph-sign-in", {"action": "start"}, format="json").status_code == 400
        wrong_mailbox = client.post(f"{account_endpoint}/test", {"shared_mailbox": "other@example.invalid"}, format="json")
        assert wrong_mailbox.status_code == 400
        expected_secret = "replacement-synthetic-secret"
        rotated = client.patch(account_endpoint, {"client_secret": expected_secret}, format="json")
        assert rotated.status_code == 200 and expected_secret not in rotated.content.decode()
        assert MailAccount.objects.get(pk=account_id).graph_tokens == ""
        assert client.post(f"{account_endpoint}/test", {}, format="json").status_code == 200
        assert len(token_requests) == 2

    listed = client.get("/api/correspondence/accounts").json()["results"][0]
    assert listed["client_secret_configured"] is True
    assert "client_secret" not in listed and "graph_client_secret" not in listed and "graph_tokens" not in listed


@pytest.mark.parametrize(
    ("provider_status", "app_status", "message"),
    [
        (403, 403, "denied read access to this mailbox"),
        (503, 424, "Microsoft Graph could not complete the request"),
    ],
)
def test_graph_connection_reports_provider_failures(client, user, monkeypatch, provider_status, app_status, message):
    monkeypatch.setenv("TEST_GRAPH_FAILURE_TOKEN", "synthetic-test-token")
    account = MailAccount.objects.create(
        name="Shared mailbox", kind=MailAccount.Kind.MICROSOFT_GRAPH, created_by=user,
        shared_mailbox=SHARED_MAILBOX, secret_env_var="TEST_GRAPH_FAILURE_TOKEN",
    )

    def fail(request, timeout=30):
        assert request.full_url.startswith(f"{SHARED_GRAPH}mailFolders?")
        raise HTTPError(request.full_url, provider_status, "upstream diagnostic content", {}, None)

    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=fail):
        response = client.post(f"/api/correspondence/accounts/{account.id}/test", {}, format="json")

    assert response.status_code == app_status
    assert message in response.json()["detail"]
    assert "upstream diagnostic content" not in response.content.decode()
