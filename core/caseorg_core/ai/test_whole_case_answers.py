"""Questions across several documents and the whole case."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

import pytest

from caseorg_core.ai.tests import PUBLIC_TEXT
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant

from caseorg_core.ai.mcp_server import handle_jsonrpc_message
from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import providers as provider_service


@pytest.fixture
def ask_case(admin_user):
    """A clean case so each source has exactly one reading and one version."""
    from rest_framework.test import APIClient

    from caseorg_core.cases.models import Proceeding

    case = Proceeding.objects.create(code="C1", title="Synthetic questions", court="Test",
                                     court_file_number="S-1", is_synthetic=True)
    client = APIClient()
    client.force_authenticate(user=admin_user)
    return {"user": admin_user, "C1": case, "client": client}


@pytest.mark.skipif(os.getenv("CASEORG_TEST_LOCAL_CITATIONS") != "1", reason="requires local Ollama with qwen3.5:4b-q4_K_M")
def test_real_local_multi_document_and_case_questions(ask_case):
    from caseorg_core.documents import fixtures

    user, case = ask_case["user"], ask_case["C1"]
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M",
                                       base_url="http://127.0.0.1:11434", timeout_s=300, supports_tools=True)
    with patch.object(fixtures, "text_pdf", side_effect=lambda pages, **kw: pages):
        pages = fixtures.ev0042_email_pdf()
    make_source(user, case, "EV-0042", [("\n".join(lines), "embedded") for lines in pages])
    make_source(user, case, "EV-0043", [
        ("Delivery receipt - Harbour Supply Co. (synthetic)\nOrder 5521, balcony membrane materials", "embedded"),
        ("RECEIVED IN GOOD ORDER\nDelivered 215 widgets on May 8, 2024\nSigned: site supervisor", "embedded"),
    ])

    def ask(question, labels):
        q = AiQuestion.objects.create(user=user, proceeding=case, profile=profile, requested_destination="local_ai",
                                      question=question, scope_labels=labels)
        provider_service._execute_question(q)
        result = ask_case["client"].get(f"/api/proceedings/C1/ai/questions/{q.pk}").json()
        assert result["status"] == "ok", result["error_detail"]
        return result["answer"], {(c["label"], c["page"]) for c in result["citations"]}

    answer, links = ask("What does each document say about the work or approval? Quote and cite both.",
                        ["EV-0042", "EV-0043"])
    assert "pending" in answer.lower() or "no decision" in answer.lower(), (answer, links)
    assert ("EV-0042", 5) in links and any(label == "EV-0043" for label, page in links), (answer, links)
    answer, links = ask("Which order number appears on the Harbour Supply delivery receipt? Quote and cite it.", [])
    assert "5521" in answer and ("EV-0043", 1) in links, (answer, links)
    if answer.strip(".") == "5521":
        assert links == {("EV-0043", 1)}


def test_whole_case_reference_only_retries_once_with_permitted_quotes(ask_case):
    make_source(ask_case["user"], ask_case["C1"], "EV-9501", [(PUBLIC_TEXT, "embedded")])
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    q = AiQuestion.objects.create(user=ask_case["user"], proceeding=ask_case["C1"], profile=profile,
                                  requested_destination="local_ai", question="What approval request remains pending?")
    adapter = provider_service.LocalCompatibleAdapter
    header = "[1] EV-9501 v1 p.1 #1"
    with patch.object(adapter, "answer", return_value=header) as first, patch.object(
        adapter, "complete", return_value=json.dumps({"answer": "Approval is pending.", "quotes": [PUBLIC_TEXT]}),
    ) as retry:
        provider_service._execute_question(q)
    assert q.status == "ok" and q.answer == "Approval is pending.", q.error_detail
    assert [c["label"] for c in q.citations if c["cited"]] == ["EV-9501"]
    first.assert_called_once()
    retry.assert_called_once()
    assert [p["text"] for p in json.loads(retry.call_args.args[2])["evidence"]] == [
        p["quote"] for p in first.call_args.kwargs["passages"]
    ]
    with patch.object(adapter, "answer", return_value=header), patch.object(
        adapter, "complete", return_value=json.dumps({"answer": header, "quotes": []}),
    ) as retry:
        provider_service._execute_question(q)
    retry.assert_called_once()
    assert q.status == "provider_error" and not q.answer

    def revoke(*args, **kwargs):
        UseGrant.objects.filter(acquisition__evidence_item__label="EV-9501").update(status="revoked")
        return header

    with patch.object(adapter, "answer", side_effect=revoke), patch.object(adapter, "complete") as retry:
        provider_service._execute_question(q)
    retry.assert_not_called()
    assert q.status == "provider_error" and "Access" in q.error_detail


@pytest.mark.skipif(os.getenv("CASEORG_TEST_LOCAL_CITATIONS") != "1", reason="requires local Ollama with qwen3.5:4b-q4_K_M")
def test_real_local_passage_tool_through_mcp(ask_case):
    from caseorg_core.ai.models import McpToken

    user, case = ask_case["user"], ask_case["C1"]
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M",
                                       base_url="http://127.0.0.1:11434", timeout_s=300, supports_tools=True)
    make_source(user, case, "EV-9537", [("The synthetic inspection confirmation code is MANGO-874.", "embedded")])
    _, token = McpToken.mint(name="Local test", created_by=user, destination="local_ai", proceeding=case)
    calls = []

    def dispatch(name, args, allowed, **kwargs):
        assert name == "open_passage" and name in allowed
        result = handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
            raw_token=token,
        )["result"]
        calls.append(args)
        return json.loads(result["content"][0]["text"])

    with patch.object(provider_service, "_dispatch", side_effect=dispatch):
        answer = provider_service.adapter_for(profile).answer(
            profile, user=user, proceeding=case, passages=[], run_id="local-mcp", allowed_tools=["open_passage"],
            question="Call open_passage with label EV-9537, version 1, page 1. "
                     "After the tool returns the passage, answer only with the exact inspection confirmation code. "
                     "Do not guess. A tool call is required before answering.",
        )
    assert calls and "MANGO-874" in answer, (calls, answer)


def test_whole_case_retry_checks_page_and_number_and_keeps_valid_tool_answers():
    passages = [{"label": "EV-0043", "version": 1, "page": 1, "quote": "Order 5521"}]
    tools = [{"label": "EV-0042", "version": 1, "page": 4, "quote": "Requests are processed in order."}]
    retry = provider_service._retry_local_answer
    assert retry("[EV-0042 v1 p.4 #1] Order 5521", passages, tools)
    assert retry("[EV-0043 v1 p.1 #1]", passages, tools)
    assert not retry("Order 5521 [EV-0043 v1 p.1 #1]", passages, tools)
    assert not retry("Requests are processed in order. [EV-0042 v1 p.4]", passages, tools)
    assert not retry("The records do not answer the question.", passages, tools)
