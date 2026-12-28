"""Hosted and local AI provider adapters, and the local model preset."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from caseorg_core.ai.tests import ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers as provider_service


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
    with patch.object(provider_service, "_chat_open", side_effect=fake_urlopen):
        provider_service.run_question_task(qid)

    poll = client.get(f"/api/proceedings/C1/ai/questions/{qid}")
    assert poll.status_code == 200, poll.content
    body = poll.json()
    assert body["status"] == "ok"
    assert captured_url["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert "EV-9502" in captured_payload["body"]
    assert any(c["label"] == "EV-9502" for c in body["citations"])


@pytest.mark.parametrize("response", [
    {"done_reason": "length"}, {"choices": [{"finish_reason": "length"}]},
    SimpleNamespace(stop_reason="max_tokens"), SimpleNamespace(status="incomplete"),
])
def test_provider_truncation_is_an_error(response):
    with pytest.raises(provider_service.ProviderError, match="limit"):
        provider_service._check_completion(response)


@pytest.mark.parametrize(("model", "preset", "think"), [
    ("qwen3.5:4b-q4_K_M", True, False), ("qwen3.5:4b", False, False), ("other:7b", False, None),
])
def test_qwen_is_the_local_preset_and_answers_without_a_hidden_draft(monkeypatch, model, preset, think):
    from .services import local_schema

    profile = AiProfile(kind="local_ollama", base_url="http://127.0.0.1:9", model_id=model)
    assert local_schema.enabled(profile) is preset
    sent = []

    def refuse(request, timeout):
        sent.append(json.loads(request.data))
        raise OSError("closed")

    monkeypatch.setattr(provider_service, "_chat_open", refuse)
    with pytest.raises(provider_service.ProviderError):
        provider_service._local_chat(profile, [{"role": "user", "content": "x"}], max_tokens=5, timeout=1)
    assert sent[0].get("think") is think


@pytest.mark.parametrize("retired", ["llama3.2:3b", "lfm3:1.7b"])
def test_queued_local_model_override_uses_qwen(retired):
    profile = AiProfile(kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    effective = provider_service.profile_with_overrides(profile, model_id=retired)
    assert effective.model_id == profile.model_id
    custom = provider_service.profile_with_overrides(profile, model_id="custom:7b")
    assert custom.model_id == "custom:7b"
