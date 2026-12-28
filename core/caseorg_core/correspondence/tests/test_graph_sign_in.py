"""Microsoft Graph sign-in, stored credentials and connection failures."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from caseorg_core.correspondence.models import MailAccount

from .mail_fakes import FakeHTTPResponse, SHARED_GRAPH, SHARED_MAILBOX

pytestmark = pytest.mark.django_db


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
