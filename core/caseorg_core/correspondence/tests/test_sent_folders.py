"""Folders marked as sent mail record their messages as sent by the mailbox owner."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from caseorg_core.correspondence.connectors import imap
from caseorg_core.correspondence.models import Correspondence, MailAccount
from caseorg_core.correspondence.services.sent_folders import looks_sent

from .mail_fakes import FakeHTTPResponse, FakeIMAPClient

pytestmark = pytest.mark.django_db

GRAPH = "https://graph.microsoft.com/v1.0/me/mailFolders"
OUTGOING, INCOMING, INTERNAL = (Correspondence.Direction.OUTGOING, Correspondence.Direction.INCOMING,
                                Correspondence.Direction.INTERNAL)

MESSAGES = {
    # Synthetic mail only. "self" is a copy sent to yourself: it sits in both folders.
    "Inbox1": {
        "in1": ("other@example.invalid", "me@example.invalid", "Their letter"),
        "self1": ("me@example.invalid", "me@example.invalid", "Note to self"),
    },
    "Sent1": {
        # Sent from an alias the custodian address does not match: only the folder says it was sent.
        "out1": ("me.alias@example.invalid", "other@example.invalid", "Our reply"),
        "self1": ("me@example.invalid", "me@example.invalid", "Note to self"),
    },
}


def _fake_graph(req, timeout=30):
    url = req.full_url
    assert req.get_method() == "GET"
    if url.startswith(f"{GRAPH}?"):
        body = {"value": [{"id": "Inbox1", "displayName": "Inbox"}, {"id": "Sent1", "displayName": "Sent Items"},
                          {"id": "Notes1", "displayName": "Notes"}]}
        return FakeHTTPResponse(json.dumps(body).encode())
    for folder, messages in MESSAGES.items():
        base = f"{GRAPH}/{folder}/messages"
        if url.startswith(f"{base}/delta?"):
            done = url.endswith("page=done")
            body = {"value": [] if done else [{"id": f"{folder}-{rid}"} for rid in messages],
                    "@odata.deltaLink": f"{base}/delta?page=done"}
            return FakeHTTPResponse(json.dumps(body).encode())
        if url.startswith(f"{base}/") and url.endswith("/$value"):
            rid = url.split("/")[-2].split("-", 1)[1]
            sender, to, subject = messages[rid]
            mime = (f"From: {sender}\r\nTo: {to}\r\nSubject: {subject}\r\n"
                    # 18:30 in Vancouver is already the next day in UTC.
                    "Date: Tue, 03 Mar 2026 18:30:00 -0800\r\n"
                    f"Message-ID: <{rid}@example.invalid>\r\n\r\nSynthetic body.\r\n")
            return FakeHTTPResponse(mime.encode())
    raise AssertionError(f"Unexpected Graph endpoint: {url}")


def _directions():
    return dict(Correspondence.objects.filter(evidence_item__area="correspondence").values_list("subject", "direction"))


@pytest.fixture
def account(user, monkeypatch):
    monkeypatch.setenv("TEST_SENT_GRAPH", "synthetic-token")
    return MailAccount.objects.create(
        name="Outlook", kind="microsoft_graph", secret_env_var="TEST_SENT_GRAPH", created_by=user,
        custodian="me@example.invalid", auto_apply_tags=False,
        allowed_folders=["id:Inbox1", "id:Sent1"], sent_folders=["id:Sent1"],
    )


def test_mail_from_a_sent_folder_is_recorded_as_sent_and_can_be_unmarked(client, account):
    url = f"/api/correspondence/accounts/{account.id}"
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=_fake_graph), patch(
        "caseorg_core.correspondence.services.pdf_render.build_email_pdf", return_value=(None, [])
    ):
        folders = {row["path"]: row for row in client.get(f"{url}/folders").json()["folders"]}
        assert (folders["Sent Items"]["sent"], folders["Sent Items"]["looks_sent"]) == (True, True)
        assert (folders["Inbox"]["sent"], folders["Inbox"]["looks_sent"]) == (False, False)

        synced = client.post(f"{url}/sync-all", {}, format="json").json()
        assert synced["error_count"] == 0 and synced["imported_count"] == 3

    # The copy to yourself was first archived from the inbox; the sent folder still marks it sent.
    assert _directions() == {"Their letter": INCOMING, "Our reply": OUTGOING, "Note to self": OUTGOING}

    sent_rows = client.get("/api/inbox?correspondence=1&direction=sent").json()["results"]
    assert {row["title"] for row in sent_rows} == {"Email: Our reply", "Email: Note to self"}
    assert all(row["direction"] == OUTGOING for row in sent_rows)
    received = client.get("/api/inbox?correspondence=1&direction=received").json()["results"]
    assert [row["title"] for row in received] == ["Email: Their letter"]

    # Unticking puts the messages back to what their addresses say.
    assert client.patch(url, {"sent_folders": []}, format="json").json()["sent_folders"] == []
    assert _directions() == {"Their letter": INCOMING, "Our reply": "", "Note to self": INTERNAL}

    assert client.patch(url, {"sent_folders": ["id:Sent1"]}, format="json").status_code == 200
    assert _directions()["Our reply"] == OUTGOING

    refused = client.patch(url, {"sent_folders": ["id:Notes1"]}, format="json")
    assert refused.status_code == 400 and "sent_folders" in refused.json()

    # Taking a folder out of the selection stops it counting as sent mail.
    narrowed = client.patch(url, {"allowed_folders": ["id:Inbox1"]}, format="json").json()
    assert narrowed["sent_folders"] == [] and _directions()["Our reply"] == ""


def test_sent_mail_gives_its_sent_date_in_a_case(client, account):
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=_fake_graph), patch(
        "caseorg_core.correspondence.services.pdf_render.build_email_pdf", return_value=(None, [])
    ):
        client.post(f"/api/correspondence/accounts/{account.id}/sync-all", {}, format="json")
    rows = {row["title"]: row for row in client.get("/api/inbox?correspondence=1").json()["results"]}
    ids = [rows["Email: Our reply"]["id"], rows["Email: Their letter"]["id"]]
    assert client.post("/api/inbox/bulk", {"ids": ids, "action": "assign", "proceeding": "C1"},
                       format="json").status_code == 200

    listed = client.get("/api/proceedings/C1/correspondence?direction=sent").json()["results"]
    assert [(row["subject"], row["direction"]) for row in listed] == [("Our reply", OUTGOING)]
    label = listed[0]["label"]
    detail = client.get(f"/api/proceedings/C1/correspondence/{label}").json()
    assert detail["direction"] == OUTGOING and detail["sent_date"] == "2026-03-03"
    received = client.get("/api/proceedings/C1/correspondence?direction=received").json()["results"]
    assert [row["subject"] for row in received] == ["Their letter"]


def test_imap_sent_flag_and_common_names_suggest_the_sent_folder(client, user, monkeypatch):
    monkeypatch.setenv("TEST_SENT_IMAP", "synthetic-password")
    account = MailAccount.objects.create(name="IMAP", kind="imap", host="imap.example.invalid",
                                         secret_env_var="TEST_SENT_IMAP", created_by=user, sent_folders=["Archive"])
    fake = FakeIMAPClient({}, folders=[
        ((b"\\HasNoChildren",), b"/", "INBOX"),
        ((b"\\HasNoChildren", b"\\Sent"), b"/", "Outbound"),
        ((b"\\HasNoChildren",), b"/", "Archive"),
    ])
    monkeypatch.setattr(imap, "_connect", lambda account: fake)
    rows = {row["path"]: row for row in client.get(f"/api/correspondence/accounts/{account.id}/folders").json()["folders"]}
    assert {path: (row["looks_sent"], row["sent"]) for path, row in rows.items()} == {
        "INBOX": (False, False), "Outbound": (True, False), "Archive": (False, True),
    }
    assert all(looks_sent(name) for name in ("Sent", "Sent Items", "INBOX.Sent", "[Gmail]/Sent Mail", "sentitems"))
    assert not any(looks_sent(name) for name in ("Inbox", "Sent to court", "Consent"))


def test_a_sent_folder_never_marks_another_message_with_the_same_number(client, account, user, monkeypatch):
    """Numbers repeat between cases: only the message that came from the folder is sent mail."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.correspondence.models import MailArchivedMessage
    from caseorg_core.correspondence.services import ledger, sent_folders
    from caseorg_core.documents.models import Acquisition, Blob, EvidenceItem

    made = []
    for n in (1, 2):
        case = Proceeding.objects.create(code=f"SENT{n}", title=f"Synthetic {n}")
        blob = Blob.objects.create(proceeding=case, sha256=str(n) * 64, size=1, media_type="message/rfc822",
                                   relative_path=f"t/{n}")
        item = EvidenceItem.objects.create(proceeding=case, label="COR-0001", title="Mail", area="correspondence",
                                           created_by=user)
        Acquisition.objects.create(evidence_item=item, blob=blob, original_filename="m.eml", request_id=f"sent-{n}",
                                   created_by=user)
        made.append(Correspondence.objects.create(evidence_item=item, subject=f"m{n}", direction=INCOMING))
    # The second case's message came from the sent folder, and was numbered differently when it arrived.
    MailArchivedMessage.objects.create(account=account, folder="Sent1", remote_id="r2", request_id="sent-2",
                                       evidence_label="COR-0009")
    assert list(ledger.item_ids(MailArchivedMessage.objects.all())) == [made[1].evidence_item_id]
    assert sent_folders.mark_sent(account, "Sent1", ["r2"]) == 1
    assert [Correspondence.objects.get(pk=c.pk).direction for c in made] == [INCOMING, OUTGOING]
