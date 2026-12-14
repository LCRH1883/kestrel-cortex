"""Tests for AI provider adapters, scope/privilege enforcement, durable snippets, embeddings, and stdio MCP."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from django.utils import timezone

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment

from caseorg_core.ai.mcp_server import handle_jsonrpc_message
from caseorg_core.ai.models import AiProfile, AiQuestion, PassageEmbedding, Snippet
from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import providers as provider_service

PUBLIC_TEXT = (
    "March 10 invoice notice: approval request remains pending pending final signature from the director."
)
PRIVILEGED_TEXT = (
    "CONFIDENTIAL ATTORNEY-CLIENT ADVICE: counsel recommends settling the pending approval dispute immediately."
)


@pytest.fixture
def ai_world(world):
    """Proceeding C1 with one normal document (EV-9501) and one privileged document (EV-9502)."""
    client = world["client"]
    user = world["user"]
    c1 = world["C1"]

    make_source(user, c1, "EV-9501", [(PUBLIC_TEXT, "embedded")])
    make_source(user, c1, "EV-9502", [(PRIVILEGED_TEXT, "embedded")])

    priv_item = EvidenceItem.objects.get(label="EV-9502")
    PrivilegeAssessment.objects.create(
        item=priv_item,
        proceeding=c1,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="Solicitor-client advice",
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    start = PUBLIC_TEXT.index("approval request")
    end = PUBLIC_TEXT.index("signature") + len("signature")
    anchor_pub = client.post(
        "/api/proceedings/C1/anchors",
        {"label": "EV-9501", "version": 1, "page": 1, "start": start, "end": end},
        format="json",
    ).json()

    priv_start = PRIVILEGED_TEXT.index("counsel recommends")
    priv_end = len(PRIVILEGED_TEXT)
    anchor_priv = client.post(
        "/api/proceedings/C1/anchors",
        {"label": "EV-9502", "version": 1, "page": 1, "start": priv_start, "end": priv_end},
        format="json",
    ).json()

    return {
        **world,
        "anchor_pub": anchor_pub,
        "anchor_priv": anchor_priv,
    }


# ------------------------------------------------------------------ profiles & destination rules


def test_profile_destination_enforcement_and_crud(ai_world):
    client = ai_world["client"]

    # Local Ollama always coerced to local_ai even if hosted_ai requested
    resp = client.post(
        "/api/ai/profiles",
        {
            "name": "Local Ollama",
            "kind": "local_ollama",
            "destination": "hosted_ai",
            "base_url": "http://localhost:11434",
            "model_id": "llama3.1:8b",
            "is_default": True,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    local_p = resp.json()
    assert local_p["destination"] == "local_ai"

    # OpenAI always coerced to hosted_ai even if local_ai requested
    resp = client.post(
        "/api/ai/profiles",
        {
            "name": "OpenAI GPT",
            "kind": "openai",
            "destination": "local_ai",
            "model_id": "gpt-4.1-mini",
            "api_key_env": "TEST_OPENAI_KEY",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.content
    hosted_p = resp.json()
    assert hosted_p["destination"] == "hosted_ai"

    # Reject secret-looking api_key_env
    bad = client.post(
        "/api/ai/profiles",
        {"name": "Bad", "kind": "openai", "model_id": "gpt-4.1", "api_key_env": "sk-test"},
        format="json",
    )
    assert bad.status_code == 400

    # Patch & delete
    patch_resp = client.patch(f"/api/ai/profiles/{hosted_p['id']}", {"enabled": False}, format="json")
    assert patch_resp.status_code == 200 and patch_resp.json()["enabled"] is False
    del_resp = client.delete(f"/api/ai/profiles/{hosted_p['id']}")
    assert del_resp.status_code == 200


# ------------------------------------------------------------------ privilege & scope enforcement


def test_privilege_allowed_for_local_ai_and_denied_for_hosted_ai(ai_world):
    user = ai_world["user"]
    c1 = ai_world["C1"]

    local_hits = embedding_service.hybrid_retrieve(user, c1, "counsel recommends settling", destination="local_ai")
    hosted_hits = embedding_service.hybrid_retrieve(user, c1, "counsel recommends settling", destination="hosted_ai")

    local_labels = {h["label"] for h in local_hits}
    hosted_labels = {h["label"] for h in hosted_hits}

    assert "EV-9502" in local_labels
    assert "EV-9502" not in hosted_labels


def test_hosted_openai_adapter_never_receives_privileged_text_and_supports_tool_calls(ai_world, monkeypatch):
    client = ai_world["client"]
    monkeypatch.setenv("TEST_OPENAI_KEY", "fake-openai-key")

    profile = AiProfile.objects.create(
        name="OpenAI Hosted",
        kind=AiProfile.Kind.OPENAI,
        model_id="gpt-4.1-mini",
        api_key_env="TEST_OPENAI_KEY",
        supports_tools=True,
    )

    captured_inputs: list[str] = []
    call_count = {"n": 0}

    def fake_responses_create(**kwargs):
        call_count["n"] += 1
        captured_inputs.append(json.dumps(kwargs.get("input", [])))
        if call_count["n"] == 1:
            return SimpleNamespace(
                output=[
                    SimpleNamespace(
                        type="function_call",
                        name="search_case",
                        call_id="call_1",
                        arguments=json.dumps({"query": "approval request"}),
                    )
                ],
                output_text="",
            )
        return SimpleNamespace(
            output=[],
            output_text="The approval request remains pending [EV-9501 v1 p.1].",
        )

    fake_openai_mod = SimpleNamespace(
        OpenAI=lambda **kw: SimpleNamespace(responses=SimpleNamespace(create=fake_responses_create))
    )
    monkeypatch.setitem(sys.modules, "openai", fake_openai_mod)

    resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What does the case say about approval and counsel settling?", "profile_id": profile.id},
        format="json",
    )
    assert resp.status_code == 202, resp.content
    queued = resp.json()
    assert queued["status"] == "queued"

    provider_service.run_question_task(queued["id"])
    poll = client.get(f"/api/proceedings/C1/ai/questions/{queued['id']}")
    assert poll.status_code == 200, poll.content
    body = poll.json()
    assert body["status"] == "ok"
    assert body["started_at"] is not None and body["finished_at"] is not None
    assert "EV-9501" in body["answer"]
    assert any(c["label"] == "EV-9501" for c in body["citations"])

    # Verify privileged content was NEVER sent in any OpenAI payload or tool result!
    combined_sent = "\n".join(captured_inputs)
    assert "CONFIDENTIAL ATTORNEY-CLIENT ADVICE" not in combined_sent
    assert "EV-9502" not in combined_sent


def test_anthropic_adapter_tool_use_and_missing_credentials_auth_error(ai_world, monkeypatch):
    client = ai_world["client"]
    monkeypatch.delenv("MISSING_CLAUDE_KEY", raising=False)

    profile = AiProfile.objects.create(
        name="Claude Hosted",
        kind=AiProfile.Kind.ANTHROPIC,
        model_id="claude-sonnet-4-5",
        api_key_env="MISSING_CLAUDE_KEY",
        supports_tools=True,
    )

    # Missing credentials -> fast-fail auth_error (distinct from no_results)
    err_resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What is pending?", "profile_id": profile.id},
        format="json",
    )
    assert err_resp.status_code == 201
    assert err_resp.json()["status"] == "auth_error"
    assert "MISSING_CLAUDE_KEY" in err_resp.json()["error_detail"]

    # Ordinary search still works even when AI credentials are missing
    search_resp = client.get("/api/proceedings/C1/search?q=approval+request")
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] >= 1

    # Now provide key and mock anthropic SDK with Messages tool_use
    monkeypatch.setenv("MISSING_CLAUDE_KEY", "fake-anthropic-key")
    rounds = {"n": 0}

    def fake_messages_create(**kwargs):
        rounds["n"] += 1
        if rounds["n"] == 1:
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        type="tool_use",
                        id="tu_1",
                        name="open_passage",
                        input={"label": "EV-9501", "version": 1, "page": 1},
                    )
                ]
            )
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="Per [EV-9501 v1 p.1], the approval request is pending.")
            ]
        )

    fake_anthropic_mod = SimpleNamespace(
        Anthropic=lambda **kw: SimpleNamespace(messages=SimpleNamespace(create=fake_messages_create))
    )
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic_mod)

    ok_resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What is the approval status?", "profile_id": profile.id},
        format="json",
    )
    assert ok_resp.status_code == 202
    assert ok_resp.json()["status"] == "queued"

    provider_service.run_question_task(ok_resp.json()["id"])
    polled = client.get(f"/api/proceedings/C1/ai/questions/{ok_resp.json()['id']}")
    assert polled.status_code == 200
    assert polled.json()["status"] == "ok"
    assert "pending" in polled.json()["answer"]


def test_local_hermes_adapter_allows_privileged_and_never_falls_back(ai_world):
    client = ai_world["client"]
    profile = AiProfile.objects.create(
        name="Hermes Local",
        kind=AiProfile.Kind.HERMES_LOCAL,
        base_url="http://127.0.0.1:8080",
        model_id="NousResearch/Hermes-3-Llama-3.1-8B",
    )
    assert profile.destination == AiProfile.Destination.LOCAL_AI

    captured_url = {}
    captured_payload = {}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "choices": [{"message": {"content": "Counsel memo [EV-9502 v1 p.1] advises settling."}}]
            }).encode("utf-8")

    def fake_urlopen(req, timeout=60):
        captured_url["url"] = req.full_url
        captured_payload["body"] = req.data.decode("utf-8")
        return FakeResp()

    resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What did counsel recommend about settling?", "profile_id": profile.id},
        format="json",
    )
    assert resp.status_code == 202, resp.content
    qid = resp.json()["id"]
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        provider_service.run_question_task(qid)

    poll = client.get(f"/api/proceedings/C1/ai/questions/{qid}")
    assert poll.status_code == 200, poll.content
    body = poll.json()
    assert body["status"] == "ok"
    assert captured_url["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert "EV-9502" in captured_payload["body"]
    assert any(c["label"] == "EV-9502" for c in body["citations"])


def test_async_question_enqueues_task_and_handles_worker_failure(ai_world, monkeypatch):
    client = ai_world["client"]
    profile = AiProfile.objects.create(
        name="Local Ollama Async",
        kind=AiProfile.Kind.LOCAL_OLLAMA,
        base_url="http://127.0.0.1:11434",
        model_id="llama3.1:8b",
    )
    queued_calls: list[tuple] = []
    monkeypatch.setattr(provider_service, "async_task", lambda *a, **kw: queued_calls.append((a, kw)))
    monkeypatch.setattr(provider_service.transaction, "on_commit", lambda fn: fn())

    resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What is the approval status?", "profile_id": profile.id},
        format="json",
    )
    assert resp.status_code == 202, resp.content
    qid = resp.json()["id"]
    assert resp.json()["status"] == "queued"
    assert len(queued_calls) == 1
    assert queued_calls[0][0][0] == "caseorg_core.ai.services.providers.run_question_task"
    assert queued_calls[0][0][1] == qid

    with patch.object(
        provider_service.LocalCompatibleAdapter,
        "answer",
        side_effect=provider_service.ProviderError("Ollama down", AiQuestion.Status.PROVIDER_ERROR),
    ):
        provider_service.run_question_task(qid)

    poll = client.get(f"/api/proceedings/C1/ai/questions/{qid}")
    assert poll.status_code == 200
    assert poll.json()["status"] == "provider_error"
    assert "Ollama down" in poll.json()["error_detail"]
    assert poll.json()["finished_at"] is not None

    # Running the task a second time is a safe no-op once no longer queued.
    with patch.object(provider_service.LocalCompatibleAdapter, "answer", side_effect=AssertionError("should not re-run")):
        provider_service.run_question_task(qid)


def test_ai_settings_permission_hook_single_user_and_multi_user(ai_world):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    User = get_user_model()
    User.objects.create_user("member", password="synthetic-password-123", is_staff=False)
    # Two active users now exist (fixture user + member), so multi-user gate applies.
    member_client = APIClient()
    assert member_client.login(username="member", password="synthetic-password-123")

    # Non-staff can still list profiles (needed for Ask), but cannot mutate profiles or manage tokens.
    assert member_client.get("/api/ai/profiles").status_code == 200
    assert member_client.post(
        "/api/ai/profiles",
        {"name": "Blocked", "kind": "local_ollama", "model_id": "llama3.1:8b"},
        format="json",
    ).status_code == 403
    assert member_client.get("/api/ai/mcp-tokens").status_code == 403
    assert member_client.post(
        "/api/ai/mcp-tokens",
        {"name": "blocked-tok", "destination": "hosted_ai"},
        format="json",
    ).status_code == 403

    # Staff user can manage AI settings even in multi-user mode.
    staff = ai_world["user"]
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])
    staff_resp = ai_world["client"].post(
        "/api/ai/mcp-tokens",
        {"name": "staff-tok", "destination": "hosted_ai"},
        format="json",
    )
    assert staff_resp.status_code == 201
    assert ai_world["client"].post(f"/api/ai/mcp-tokens/{staff_resp.json()['id']}/revoke").status_code == 200


# ------------------------------------------------------------------ durable snippets & review


def test_propose_snippet_idempotency_immutability_and_optimistic_concurrency(ai_world):
    client = ai_world["client"]
    anchor_id = ai_world["anchor_pub"]["id"]

    # Propose snippet (idempotent)
    payload = {
        "anchor_ids": [anchor_id],
        "kind": "quote",
        "explanation": "Invoice approval remained pending on March 10.",
        "topic_tags": ["approval", "invoice"],
        "claim_local_id": "A12",
        "idempotency_key": "idem-001",
        "run_id": "run-1",
        "provider_name": "Hermes Local",
        "model_id": "hermes-3",
    }
    r1 = client.post("/api/proceedings/C1/snippets", payload, format="json")
    assert r1.status_code == 201, r1.content
    s1 = r1.json()
    assert s1["created"] is True
    assert s1["status"] == "candidate"
    assert "approval request remains pending" in s1["verbatim_text"]
    assert len(s1["quote_sha256"]) == 64
    orig_verbatim = s1["verbatim_text"]
    orig_sha = s1["quote_sha256"]

    # Duplicate proposal with same (proceeding, run_id, idempotency_key) returns original
    r2 = client.post("/api/proceedings/C1/snippets", payload, format="json")
    assert r2.status_code == 200
    assert r2.json()["id"] == s1["id"]
    assert r2.json()["created"] is False

    # Review: edit explanation & approve with matching revision; verbatim_text MUST NOT change
    rev1 = client.post(
        f"/api/proceedings/C1/snippets/{s1['id']}/review",
        {
            "status": "approved",
            "explanation": "Director had not yet signed the March 10 approval.",
            "topic_tags": ["approval", "signature"],
            "note": "Verified against page 1",
            "expected_revision": 1,
        },
        format="json",
    )
    assert rev1.status_code == 200, rev1.content
    reviewed = rev1.json()
    assert reviewed["status"] == "approved"
    assert reviewed["revision"] == 2
    assert reviewed["explanation"] == "Director had not yet signed the March 10 approval."
    assert reviewed["verbatim_text"] == orig_verbatim
    assert reviewed["quote_sha256"] == orig_sha
    assert len(reviewed["reviews"]) == 1
    assert reviewed["reviews"][0]["new_status"] == "approved"

    # Stale revision -> 409 conflict
    conflict = client.post(
        f"/api/proceedings/C1/snippets/{s1['id']}/review",
        {"status": "rejected", "expected_revision": 1},
        format="json",
    )
    assert conflict.status_code == 409


def test_approved_snippet_surfaces_in_search_and_revoked_grant_hides_immediately(ai_world):
    client = ai_world["client"]
    anchor_id = ai_world["anchor_pub"]["id"]

    # Propose & approve a snippet with distinct wording in explanation ("bottleneck")
    created = client.post(
        "/api/proceedings/C1/snippets",
        {
            "anchor_ids": [anchor_id],
            "kind": "summary",
            "explanation": "Executive sign-off bottleneck on the March invoice.",
            "topic_tags": ["bottleneck"],
        },
        format="json",
    ).json()
    client.post(
        f"/api/proceedings/C1/snippets/{created['id']}/review",
        {"status": "approved", "expected_revision": 1},
        format="json",
    )

    # Ordinary search finds the approved snippet by its explanation wording!
    search_resp = client.get("/api/proceedings/C1/search?q=bottleneck")
    assert search_resp.status_code == 200, search_resp.content
    hits = search_resp.json()["results"]
    assert any(h["kind"] == "approved_snippet" and h["id"] == created["id"] for h in hits)

    # Reindex embeddings endpoint
    idx_resp = client.post("/api/proceedings/C1/ai/reindex-embeddings", {}, format="json")
    assert idx_resp.status_code == 200
    assert idx_resp.json()["blocks_indexed"] >= 2
    assert idx_resp.json()["snippets_indexed"] >= 1
    assert PassageEmbedding.objects.filter(snippet_id=created["id"]).exists()

    # Revoke the UseGrant on EV-9501 -> snippet disappears immediately from list AND search!
    item = EvidenceItem.objects.get(label="EV-9501")
    UseGrant.objects.filter(acquisition__evidence_item=item, proceeding=ai_world["C1"]).update(
        status=UseGrant.Status.REVOKED
    )

    listed = client.get("/api/proceedings/C1/snippets").json()
    assert all(s["id"] != created["id"] for s in listed)

    search_after = client.get("/api/proceedings/C1/search?q=bottleneck").json()["results"]
    assert not any(h["kind"] == "approved_snippet" and h["id"] == created["id"] for h in search_after)


# ------------------------------------------------------------------ stdio MCP server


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


# ------------------------------------------------------------------ per-run tool allow-list


def _record_dispatch(monkeypatch):
    """Wrap ``dispatch_tool`` so the test sees every tool that actually ran."""
    from caseorg_core.ai.services import tools as tool_service

    ran: list[str] = []
    real = tool_service.dispatch_tool

    def spy(name, arguments, **kwargs):
        ran.append(name)
        return real(name, arguments, **kwargs)

    monkeypatch.setattr(tool_service, "dispatch_tool", spy)
    return ran


def test_openai_adapter_allow_list_limits_specs_and_refuses_other_tools(ai_world, monkeypatch):
    from caseorg_core.ai.services import tools as tool_service

    monkeypatch.setenv("TEST_OPENAI_KEY", "fake-openai-key")
    profile = AiProfile.objects.create(name="OpenAI list", kind=AiProfile.Kind.OPENAI, model_id="m",
                                       api_key_env="TEST_OPENAI_KEY", supports_tools=True)
    calls: list[dict] = []

    def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(output=[
                SimpleNamespace(type="function_call", name="search_case_law", call_id="c1",
                                arguments=json.dumps({"query": "negligence"})),
                SimpleNamespace(type="function_call", name="search_case", call_id="c2",
                                arguments=json.dumps({"query": "approval request"})),
            ], output_text="")
        return SimpleNamespace(output=[], output_text="Done.")

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(
        OpenAI=lambda **kw: SimpleNamespace(responses=SimpleNamespace(create=create))))
    ran = _record_dispatch(monkeypatch)
    adapter = provider_service.OpenAiAdapter()
    out = adapter.answer(profile, user=ai_world["user"], proceeding=ai_world["C1"], question="q", passages=[],
                         run_id="t-1", allowed_tools=["search_case"])
    assert out == "Done."
    assert [t["name"] for t in calls[0]["tools"]] == ["search_case"]
    assert ran == ["search_case"]  # the disallowed call never ran
    outputs = {i["call_id"]: json.loads(i["output"]) for i in calls[1]["input"] if i.get("type") == "function_call_output"}
    assert outputs["c1"] == {"error": "The tool 'search_case_law' is not available in this run."}
    assert "error" not in outputs["c2"]

    # No list: every registered tool is offered, exactly as before.
    calls.clear()
    ran.clear()
    adapter.answer(profile, user=ai_world["user"], proceeding=ai_world["C1"], question="q", passages=[], run_id="t-2")
    assert [t["name"] for t in calls[0]["tools"]] == [t["name"] for t in tool_service.TOOL_DEFINITIONS]
    assert ran == ["search_case_law", "search_case"]

    # An empty list offers no tools at all and refuses every call.
    calls.clear()
    ran.clear()
    adapter.answer(profile, user=ai_world["user"], proceeding=ai_world["C1"], question="q", passages=[], run_id="t-3",
                   allowed_tools=[])
    assert "tools" not in calls[0] and ran == []


def test_anthropic_adapter_allow_list_limits_specs_and_refuses_other_tools(ai_world, monkeypatch):
    monkeypatch.setenv("TEST_CLAUDE_KEY", "fake-anthropic-key")
    profile = AiProfile.objects.create(name="Claude list", kind=AiProfile.Kind.ANTHROPIC, model_id="m",
                                       api_key_env="TEST_CLAUDE_KEY", supports_tools=True)
    calls: list[dict] = []

    def create(**kwargs):
        calls.append({**kwargs, "messages": list(kwargs["messages"])})
        if len(calls) == 1:
            return SimpleNamespace(content=[
                SimpleNamespace(type="tool_use", id="tu_1", name="search_legislation", input={"query": "limitation"}),
                SimpleNamespace(type="tool_use", id="tu_2", name="open_passage",
                                input={"label": "EV-9501", "version": 1, "page": 1}),
            ])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="Done.")])

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(
        Anthropic=lambda **kw: SimpleNamespace(messages=SimpleNamespace(create=create))))
    ran = _record_dispatch(monkeypatch)
    out = provider_service.AnthropicAdapter().answer(
        profile, user=ai_world["user"], proceeding=ai_world["C1"], question="q", passages=[], run_id="t-4",
        allowed_tools=("open_passage", "search_case"))
    assert out == "Done."
    assert sorted(t["name"] for t in calls[0]["tools"]) == ["open_passage", "search_case"]
    assert ran == ["open_passage"]
    results = {r["tool_use_id"]: json.loads(r["content"]) for r in calls[1]["messages"][-1]["content"]}
    assert results["tu_1"] == {"error": "The tool 'search_legislation' is not available in this run."}
    assert "error" not in results["tu_2"]


def test_local_adapter_supports_tool_calls_and_allow_list(ai_world, monkeypatch):
    profile = AiProfile.objects.create(
        name="Ollama tools",
        kind=AiProfile.Kind.LOCAL_OLLAMA,
        base_url="http://127.0.0.1:11434",
        model_id="llama3.1:8b",
        supports_tools=True,
    )
    sent_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, body: dict):
            self._raw = json.dumps(body).encode("utf-8")

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(req, timeout=60):
        payload = json.loads(req.data.decode("utf-8"))
        sent_payloads.append(payload)
        if len(sent_payloads) == 1:
            return _FakeResp({
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "lc_1", "function": {"name": "search_legislation", "arguments": {"query": "limitation"}}},
                        {
                            "id": "lc_2",
                            "function": {
                                "name": "open_passage",
                                "arguments": json.dumps({"label": "EV-9501", "version": 1, "page": 1}),
                            },
                        },
                    ],
                }
            })
        return _FakeResp({"message": {"role": "assistant", "content": "Verified with EV-9501."}})

    monkeypatch.setattr(provider_service.urllib.request, "urlopen", fake_urlopen)
    ran = _record_dispatch(monkeypatch)
    out = provider_service.LocalCompatibleAdapter().answer(
        profile,
        user=ai_world["user"],
        proceeding=ai_world["C1"],
        question="q",
        passages=[],
        run_id="t-local",
        allowed_tools=("open_passage", "search_case"),
    )
    assert out == "Verified with EV-9501."
    assert sorted(t["function"]["name"] for t in sent_payloads[0]["tools"]) == ["open_passage", "search_case"]
    assert ran == ["open_passage"]
    tool_msgs = [m for m in sent_payloads[1]["messages"] if m.get("role") == "tool"]
    assert json.loads(tool_msgs[0]["content"]) == {"error": "The tool 'search_legislation' is not available in this run."}
    assert "error" not in json.loads(tool_msgs[1]["content"])

    # When supports_tools=False, tools are omitted and no tool loop runs.
    profile.supports_tools = False
    profile.save(update_fields=["supports_tools"])
    sent_payloads.clear()
    ran.clear()
    out_plain = provider_service.LocalCompatibleAdapter().answer(
        profile,
        user=ai_world["user"],
        proceeding=ai_world["C1"],
        question="q",
        passages=[],
        run_id="t-local-plain",
    )
    assert out_plain == ""
    assert "tools" not in sent_payloads[0]
    assert ran == []



@pytest.mark.django_db
@pytest.mark.parametrize("kind,url", [
    ("openai", "https://example.invalid"), ("local_ollama", "https://remote.invalid"),
    ("openai_compatible", "http://localhost@remote.invalid"),
])
def test_reindex_refuses_external_input_before_read(ai_world, kind, url):
    profile = AiProfile.objects.create(name="synthetic", kind=kind, embedding_base_url=url,
                                       supports_embeddings=True, embedding_model_id="synthetic")
    with patch.object(embedding_service, "_remote_embed") as send, patch.object(
        embedding_service.ai_scope, "permitted_version_ids"
    ) as read:
        result = ai_world["client"].post("/api/proceedings/C1/ai/reindex-embeddings",
                                         {"profile_id": profile.pk}, format="json")
        assert result.status_code == 400
        send.assert_not_called()
        read.assert_not_called()


@pytest.mark.django_db
def test_reindex_omits_held_blocks(ai_world):
    with patch.object(embedding_service.policy, "blocked_blocks",
                      side_effect=lambda v, r, d: set(r.blocks.values_list("pk", flat=True))):
        result = embedding_service.reindex_proceeding_embeddings(ai_world["user"], ai_world["C1"])
    assert result["blocks_indexed"] == 0
