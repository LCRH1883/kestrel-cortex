"""The stdio MCP server: sign-in, withdrawn tokens and the privilege filter."""

from __future__ import annotations

import json

from caseorg_core.ai.tests import PUBLIC_TEXT, ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.ai.mcp_server import handle_jsonrpc_message
from caseorg_core.ai.models import Snippet


def test_stdio_mcp_server_jsonrpc_auth_revocation_and_hosted_privilege_filter(ai_world):
    client = ai_world["client"]

    # Mint a hosted_ai token pinned to C1 (like Claude Code / Codex)
    tok_resp = client.post(
        "/api/ai/mcp-tokens",
        {"name": "claude-code", "proceeding_code": "C1", "destination": "hosted_ai"},
        format="json",
    )
    assert tok_resp.status_code == 201, tok_resp.content
    tok_data = tok_resp.json()
    raw_token = tok_data["token"]
    assert raw_token.startswith("co_mcp_")

    # 1. initialize
    init_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        raw_token=raw_token,
    )
    assert init_resp["result"]["serverInfo"]["name"] == "case-organizer-mcp"

    # 2. tools/list -> every registered tool exposed (case, case-law, legislation, analysis)
    list_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        raw_token=raw_token,
    )
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert tool_names == {
        "search_case",
        "open_passage",
        "get_claim_brief",
        "list_evidence_uses",
        "resolve_binder_location",
        "list_authority_pinpoints",
        "propose_claim",
        "propose_position",
        "propose_argument",
        "propose_evidence_use",
        "propose_comment",
        "propose_tag",
        "propose_draft",
        "propose_snippet",
        "propose_task",
        "propose_event",
        "search_case_law",
        "read_case_law",
        "lookup_citation",
        "propose_authority",
        "get_treatment",
        "search_legislation",
        "read_legislation_section",
        "get_incident_brief",
        "get_event_context",
        "get_issue_matrix",
        "find_relationship_paths",
        "list_key_event_candidates",
        "get_argument_proof",
        "compare_source_statements",
        "propose_graph_suggestion",
        "list_binder_sections",
        "propose_binder_order",
        "propose_translation",
        "list_rows_to_order",
        "propose_list_order",
    }

    # 3. tools/call search_case on privileged text with hosted_ai token -> EV-9502 excluded!
    search_call = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_case", "arguments": {"query": "counsel recommends settling"}},
        },
        raw_token=raw_token,
    )
    payload = json.loads(search_call["result"]["content"][0]["text"])
    assert all(r["label"] != "EV-9502" for r in payload["results"])

    public = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 30, "method": "tools/call", "params": {
            "name": "open_passage", "arguments": {"label": "EV-9501", "version": "1", "page": "1"},
        }},
        raw_token=raw_token,
    )
    assert json.loads(public["result"]["content"][0]["text"])["text"] == PUBLIC_TEXT

    # 4. tools/call open_passage on EV-9502 with hosted_ai token -> denied!
    open_priv = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9502", "version": 1, "page": 1}},
        },
        raw_token=raw_token,
    )
    assert open_priv["result"]["isError"] is True
    assert "denied" in open_priv["result"]["content"][0]["text"].lower()

    # 5. tools/call propose_snippet on permitted public anchor -> creates a pending Proposal (never directly mutates Snippet)
    from caseorg_core.ai.models import Proposal

    snippets_before = Snippet.objects.count()
    prop_call = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "propose_snippet",
                "arguments": {
                    "title": "Pending approval excerpt",
                    "body": "Proposed via MCP",
                    "anchor_ids": [ai_world["anchor_pub"]["id"]],
                    "kind": "quote",
                },
            },
        },
        raw_token=raw_token,
    )
    prop_payload = json.loads(prop_call["result"]["content"][0]["text"])
    assert prop_payload["status"] == "pending"
    assert prop_payload["kind"] == "snippet"
    assert Proposal.objects.filter(id=prop_payload["proposal_id"], status=Proposal.Status.PENDING).exists()
    assert Snippet.objects.count() == snippets_before

    # 6. Revoke token -> subsequent JSON-RPC calls rejected immediately!
    rev_resp = client.post(f"/api/ai/mcp-tokens/{tok_data['id']}/revoke")
    assert rev_resp.status_code == 200 and rev_resp.json()["active"] is False

    denied = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 6, "method": "tools/list", "params": {}},
        raw_token=raw_token,
    )
    assert "error" in denied
    assert "revoked" in denied["error"]["message"].lower()
