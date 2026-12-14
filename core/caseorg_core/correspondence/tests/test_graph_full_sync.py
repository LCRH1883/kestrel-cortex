"""Outlook folder sync reads every message, not only the newest page."""

from __future__ import annotations

import importlib
import json
import re
import urllib.parse
from unittest.mock import patch

import pytest
from django.apps import apps

from caseorg_core.correspondence.models import MailAccount, MailArchivedMessage, MailSyncState

from .test_mail_accounts import FakeHTTPResponse

pytestmark = pytest.mark.django_db

BASE = "https://graph.microsoft.com/v1.0/me/mailFolders/Box1/messages"
IDS = [f"m{i}" for i in range(5)]
seen_prefer: list[str] = []


def _fake_graph(req, timeout=30):
    """Mimic Graph message delta: $top caps the whole round; odata.maxpagesize only sizes pages."""
    url = req.full_url
    if url.startswith(f"{BASE}/delta?"):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        prefer = req.get_header("Prefer") or ""
        seen_prefer.append(prefer)
        if "$top" in query:
            ids, more = IDS[: int(query["$top"][0])], False
        else:
            start = int(query.get("skip", ["0"])[0])
            size = int(re.search(r"odata\.maxpagesize=(\d+)", prefer).group(1))
            ids, more = IDS[start:start + size], start + size < len(IDS)
        body = {"value": [{"id": rid} for rid in ids]}
        if more:
            body["@odata.nextLink"] = f"{BASE}/delta?skip={start + size}"
        else:
            body["@odata.deltaLink"] = f"{BASE}/delta?token=done"
        return FakeHTTPResponse(json.dumps(body).encode())
    if url.startswith(f"{BASE}/") and url.endswith("/$value"):
        rid = url.split("/")[-2]
        mime = (f"From: other@example.invalid\r\nTo: me@example.invalid\r\nSubject: Letter {rid}\r\n"
                f"Date: Tue, 03 Mar 2026 10:00:00 -0800\r\nMessage-ID: <{rid}@example.invalid>\r\n\r\nSynthetic.\r\n")
        return FakeHTTPResponse(mime.encode())
    raise AssertionError(f"Unexpected Graph endpoint: {url}")


@pytest.fixture
def account(user, monkeypatch):
    monkeypatch.setenv("TEST_FULL_GRAPH", "synthetic-token")
    return MailAccount.objects.create(
        name="Outlook", kind="microsoft_graph", secret_env_var="TEST_FULL_GRAPH", created_by=user,
        custodian="me@example.invalid", auto_apply_tags=False, allowed_folders=["id:Box1"],
    )


def test_sync_pages_through_the_whole_folder(client, account):
    seen_prefer.clear()
    with patch("caseorg_core.correspondence.connectors.graph.urlopen", side_effect=_fake_graph), patch(
        "caseorg_core.correspondence.services.pdf_render.build_email_pdf", return_value=(None, [])
    ):
        res = client.post(f"/api/correspondence/accounts/{account.id}/sync-all",
                          {"limit_per_folder": 2}, format="json").json()
    assert res["error_count"] == 0 and res["imported_count"] == len(IDS)
    assert MailArchivedMessage.objects.filter(account=account).count() == len(IDS)
    assert all("odata.maxpagesize=2" in prefer and 'IdType="ImmutableId"' in prefer for prefer in seen_prefer)


def test_upgrade_restarts_outlook_folder_sync(account, user):
    imap_account = MailAccount.objects.create(name="IMAP", kind="imap", host="imap.example.invalid", created_by=user)
    graph_state = MailSyncState.objects.create(account=account, folder=":Box1", delta_link=f"{BASE}/delta?token=old")
    imap_state = MailSyncState.objects.create(account=imap_account, folder="INBOX", delta_link="keep")
    migration = importlib.import_module("caseorg_core.correspondence.migrations.0016_reset_graph_delta_links")
    migration.reset_graph_delta_links(apps, None)
    graph_state.refresh_from_db()
    imap_state.refresh_from_db()
    assert graph_state.delta_link == "" and imap_state.delta_link == "keep"
