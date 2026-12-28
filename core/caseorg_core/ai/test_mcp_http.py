"""Tests for the Streamable HTTP MCP endpoint (/mcp): auth, JSON-RPC dispatch, policy, and loopback guard."""

from __future__ import annotations

import json
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from caseorg_core.ai.models import AiProfile, McpToken
from caseorg_core.ai.tests import ai_world  # noqa: F401 - pytest fixture
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture


def _post_mcp(client: Client, payload: dict, *, token: str | None = None, **extra):
    headers = dict(extra)
    if token is not None:
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return client.post(
        "/mcp",
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


def test_mcp_http_auth_methods_and_session_cookie_rejected(ai_world):  # noqa: F811
    raw_client = Client()

    # Unsupported methods -> 405 with Allow: POST
    get_resp = raw_client.get("/mcp")
    assert get_resp.status_code == 405
    assert get_resp["Allow"] == "POST"

    # Missing Authorization header -> 401 + WWW-Authenticate: Bearer
    no_auth = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert no_auth.status_code == 401
    assert "Bearer" in no_auth["WWW-Authenticate"]

    # Invalid token -> 401
    bad_auth = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token="co_mcp_not_real")
    assert bad_auth.status_code == 401
    assert "Bearer" in bad_auth["WWW-Authenticate"]

    # Session cookies alone (even an authenticated user) MUST NOT authenticate /mcp
    logged_in = ai_world["client"]
    cookie_only = logged_in.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, format="json")
    assert cookie_only.status_code == 401
    assert "Bearer" in cookie_only["WWW-Authenticate"]

    # Revoked and expired tokens -> 401
    user = ai_world["user"]
    tok_revoked, raw_revoked = McpToken.mint(
        name="revoked", created_by=user, destination=AiProfile.Destination.HOSTED_AI, proceeding=ai_world["C1"]
    )
    tok_revoked.revoked_at = timezone.now()
    tok_revoked.save(update_fields=["revoked_at"])
    assert _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_revoked).status_code == 401

    _, raw_expired = McpToken.mint(
        name="expired",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=ai_world["C1"],
        expires_at=timezone.now() - timedelta(minutes=5),
    )
    assert _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_expired).status_code == 401


def test_mcp_http_jsonrpc_lifecycle_and_policy_enforcement(ai_world):  # noqa: F811
    raw_client = Client()
    user = ai_world["user"]
    c1 = ai_world["C1"]

    hosted_tok, raw_hosted = McpToken.mint(
        name="http-hosted",
        created_by=user,
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=c1,
    )
    assert hosted_tok.last_used_at is None

    # initialize
    init_resp = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, token=raw_hosted)
    assert init_resp.status_code == 200
    assert init_resp["Content-Type"].startswith("application/json")
    assert init_resp.json()["result"]["serverInfo"]["name"] == "case-organizer-mcp"

    hosted_tok.refresh_from_db()
    assert hosted_tok.last_used_at is not None

    # notifications/initialized -> 202 empty
    notif_resp = _post_mcp(
        raw_client, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, token=raw_hosted
    )
    assert notif_resp.status_code == 202

    # ping
    ping_resp = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 2, "method": "ping"}, token=raw_hosted)
    assert ping_resp.status_code == 200
    assert ping_resp.json()["result"] == {}

    # tools/list
    list_resp = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}, token=raw_hosted)
    assert list_resp.status_code == 200
    tool_names = {t["name"] for t in list_resp.json()["result"]["tools"]}
    assert "search_case" in tool_names and "open_passage" in tool_names

    # tools/call: hosted_ai token excludes privileged EV-9502
    search_resp = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "search_case", "arguments": {"query": "counsel recommends settling"}},
        },
        token=raw_hosted,
    )
    assert search_resp.status_code == 200
    search_payload = json.loads(search_resp.json()["result"]["content"][0]["text"])
    assert all(r["label"] != "EV-9502" for r in search_payload["results"])

    open_priv = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        token=raw_hosted,
    )
    assert open_priv.status_code == 200
    assert open_priv.json()["result"]["isError"] is True

    # local_ai token can read privileged EV-9502, but revoked grant denies EV-9501
    _, raw_local = McpToken.mint(
        name="http-local",
        created_by=user,
        destination=AiProfile.Destination.LOCAL_AI,
        proceeding=c1,
    )
    open_local_priv = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        token=raw_local,
    )
    assert open_local_priv.status_code == 200
    assert open_local_priv.json()["result"]["isError"] is False

    item_pub = EvidenceItem.objects.get(label="EV-9501")
    UseGrant.objects.filter(acquisition__evidence_item=item_pub, proceeding=c1).update(status=UseGrant.Status.REVOKED)
    open_revoked = _post_mcp(
        raw_client,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9501", "version": 1, "page": 1}},
        },
        token=raw_local,
    )
    assert open_revoked.status_code == 200
    assert open_revoked.json()["result"]["isError"] is True


def test_mcp_http_loopback_guard_in_desktop_mode(ai_world, monkeypatch, settings):  # noqa: F811
    raw_client = Client()
    _, raw_tok = McpToken.mint(
        name="desktop-tok",
        created_by=ai_world["user"],
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=ai_world["C1"],
    )

    settings.MCP_HTTP_ALLOW_REMOTE = None
    monkeypatch.setenv("CASEORG_EDITION", "desktop")

    # Loopback allowed
    ok = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_tok, REMOTE_ADDR="127.0.0.1")
    assert ok.status_code == 200
    ok_v6 = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_tok, REMOTE_ADDR="::1")
    assert ok_v6.status_code == 200

    # Non-loopback REMOTE_ADDR or X-Forwarded-For rejected with 403
    denied_remote = _post_mcp(
        raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_tok, REMOTE_ADDR="192.168.1.42"
    )
    assert denied_remote.status_code == 403

    denied_fwd = _post_mcp(
        raw_client,
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        token=raw_tok,
        REMOTE_ADDR="127.0.0.1",
        HTTP_X_FORWARDED_FOR="203.0.113.10, 127.0.0.1",
    )
    assert denied_fwd.status_code == 403

    # Server edition permits remote requests behind reverse proxy
    monkeypatch.setenv("CASEORG_EDITION", "server")
    server_ok = _post_mcp(
        raw_client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=raw_tok, REMOTE_ADDR="192.168.1.42"
    )
    assert server_ok.status_code == 200


def test_mcp_http_protocol_negotiation_notifications_trailing_slash_and_unpinned_schema(ai_world):  # noqa: F811
    raw_client = Client()
    _, raw_tok = McpToken.mint(
        name="all-proc",
        created_by=ai_world["user"],
        destination=AiProfile.Destination.HOSTED_AI,
        proceeding=None,
    )

    # Trailing slash /mcp/ works without 301 POST loss
    slash_resp = raw_client.post(
        "/mcp/",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw_tok}",
    )
    assert slash_resp.status_code == 200
    assert slash_resp.json()["result"]["protocolVersion"] == "2025-03-26"

    # Legacy protocolVersion still negotiated cleanly
    legacy_resp = _post_mcp(
        raw_client,
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        token=raw_tok,
    )
    assert legacy_resp.status_code == 200
    assert legacy_resp.json()["result"]["protocolVersion"] == "2024-11-05"

    # Any JSON-RPC notification (no id) returns 202 Accepted, never -32601
    cancel_resp = _post_mcp(
        raw_client,
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 99}},
        token=raw_tok,
    )
    assert cancel_resp.status_code == 202

    # Unpinned token without default proceeding marks proceeding as required in tools/list
    list_resp = _post_mcp(raw_client, {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}, token=raw_tok)
    assert list_resp.status_code == 200
    search_tool = next(t for t in list_resp.json()["result"]["tools"] if t["name"] == "search_case")
    assert "proceeding" in search_tool["inputSchema"]["properties"]
    assert "proceeding" in search_tool["inputSchema"]["required"]

    # When X-Caseorg-Proceeding default is supplied, proceeding is optional in tools/list
    list_default = _post_mcp(
        raw_client,
        {"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
        token=raw_tok,
        HTTP_X_CASEORG_PROCEEDING="C1",
    )
    assert list_default.status_code == 200
    search_tool_default = next(t for t in list_default.json()["result"]["tools"] if t["name"] == "search_case")
    assert "proceeding" not in search_tool_default["inputSchema"]["required"]


def test_mcp_string_page_and_version_still_require_access(ai_world):
    client = Client()
    _, token = McpToken.mint(name="passage", created_by=ai_world["user"],
                             destination=AiProfile.Destination.HOSTED_AI, proceeding=ai_world["C1"])

    def read(label, **overrides):
        args = {"label": label, "page": "1", "version": "1", **overrides}
        response = _post_mcp(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "open_passage", "arguments": args}}, token=token)
        return response.json()["result"]

    result = read("EV-9501")
    assert not result["isError"]
    passage = json.loads(result["content"][0]["text"])
    assert passage["page"] == passage["version"] == 1
    assert "approval request remains pending" in passage["text"]
    assert read("EV-9502")["isError"]
    assert read("EV-9501", page="1.0")["isError"]
    assert read("EV-9501", page="0")["isError"]
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-9501").update(status="revoked")
    assert read("EV-9501")["isError"]
