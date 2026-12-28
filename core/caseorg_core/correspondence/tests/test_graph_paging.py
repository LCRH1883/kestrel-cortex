"""Microsoft Graph paging, search, folder browsing and background sync into the inbox."""

from __future__ import annotations

import json
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence, MailAccount, MailArchivedMessage
from caseorg_core.documents.models import Acquisition, CaseEvidence

from .mail_fakes import FakeHTTPResponse, SHARED_GRAPH, SHARED_MAILBOX

pytestmark = pytest.mark.django_db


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
        rows = client.get("/api/inbox", scope).json()["results"]
        assert [row["label"] for row in rows] == [email, email]
        assert {p["code"] for row in rows for p in row["proceedings"]} == {"C1", "C2"}
    found = client.get("/api/correspondence/inbox-folders").json()["results"][0]["folders"]
    assert [(item["path"], item["count"]) for item in found] == [("Inbox", 1), ("Inbox/Projects", 1)]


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
