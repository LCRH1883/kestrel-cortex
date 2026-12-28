"""Capture hosted provider and managed agent inputs without using external services."""

import io
import json
from types import SimpleNamespace

import pytest

from caseorg_core.ai import mcp_server
from caseorg_core.ai.models import AgentRun, AiProfile, McpToken
from caseorg_core.ai.services import agent_runner, contact_details, providers
from caseorg_core.cases.models import Party, PartyAddress, PartyIdentifier, PartyLink, Proceeding, ProceedingParty
from caseorg_legal.people.models import CaseRole

pytestmark = pytest.mark.django_db

ADDRESS = "Blue Lantern Annex"
LINKED_ADDRESS = "Green Lantern Annex"
FIRM_WEBSITE = "lantern-counsel.example"
EMAIL = "contact@synthetic.example"
PHONE = "+1 (604) 555-0104"
UNLISTED = "570 Example Street"
CONTACTS = [ADDRESS, LINKED_ADDRESS, FIRM_WEBSITE, EMAIL, PHONE, UNLISTED]
CONTACT_TEXT = " · ".join(CONTACTS)
QUOTE = {"label": "EV-0001", "version": 1, "page": 2, "quote": f"Invoice approved. {CONTACT_TEXT}"}


@pytest.fixture
def contacts():
    case = Proceeding.objects.create(code="CONTACTS", label="Contact test", is_synthetic=True)
    other = Proceeding.objects.create(code="OTHER", label="Other test", is_synthetic=True)
    party = Party.objects.create(name="Synthetic client", kind=Party.Kind.PERSON)
    lawyer = Party.objects.create(name="Synthetic counsel", kind=Party.Kind.PERSON)
    firm = Party.objects.create(name="Synthetic firm", kind=Party.Kind.ORGANIZATION)
    linked = Party.objects.create(name="Synthetic director", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=case, party=party, role="plaintiff", side="ours")
    CaseRole.objects.create(proceeding=case, party=lawyer, firm=firm, role=CaseRole.Role.LAWYER)
    PartyLink.objects.create(from_party=linked, to_party=firm, kind=PartyLink.Kind.DIRECTOR)
    PartyAddress.objects.create(party=party, proceeding=case, kind="service", line1=ADDRESS)
    PartyAddress.objects.create(party=party, proceeding=other, kind="service", line1="Other Annex")
    PartyAddress.objects.create(party=linked, kind="business", line1=LINKED_ADDRESS)
    PartyIdentifier.objects.create(party=firm, kind="website", value=FIRM_WEBSITE)
    PartyIdentifier.objects.create(party=lawyer, kind="phone", value="555-0108")
    return case


def assert_masked(request):
    capture = json.dumps(request, ensure_ascii=False, default=vars)
    assert all(value not in capture for value in CONTACTS), capture
    assert contact_details.MASK in capture


@pytest.mark.parametrize("kind", [AiProfile.Kind.OPENAI, AiProfile.Kind.ANTHROPIC, AiProfile.Kind.OPENAI_COMPATIBLE])
def test_hosted_question_and_tool_result_are_masked(contacts, monkeypatch, kind):
    profile = AiProfile(kind=kind, destination=AiProfile.Destination.HOSTED_AI,
                        model_id="synthetic", base_url="https://provider.example")
    captured = []
    monkeypatch.setattr(providers.tool_service, "dispatch_tool",
                        lambda *args, **kwargs: {"records": [QUOTE, {EMAIL: CONTACT_TEXT}]})

    if kind == AiProfile.Kind.OPENAI:
        def create(**kwargs):
            captured.append(json.loads(json.dumps(kwargs)))
            if len(captured) == 1:
                call = SimpleNamespace(type="function_call", name="search_case", call_id="call_1", arguments="{}")
                return SimpleNamespace(output=[call])
            return SimpleNamespace(output_text="Invoice approved.")
        monkeypatch.setattr(providers.OpenAiAdapter, "_make_client",
                            lambda *args: SimpleNamespace(responses=SimpleNamespace(create=create)))
    elif kind == AiProfile.Kind.ANTHROPIC:
        def create(**kwargs):
            captured.append(json.loads(json.dumps(kwargs, default=vars)))
            if len(captured) == 1:
                call = SimpleNamespace(type="tool_use", name="search_case", id="tool_1", input={})
                return SimpleNamespace(content=[call])
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="Invoice approved.")])
        monkeypatch.setattr(providers.AnthropicAdapter, "_make_client",
                            lambda *args: SimpleNamespace(messages=SimpleNamespace(create=create)))
    else:
        def open_request(request, **kwargs):
            captured.append(json.loads(request.data))
            message = {"content": "Invoice approved."}
            if len(captured) == 1:
                message["tool_calls"] = [{"id": "call_1", "function": {"name": "search_case", "arguments": "{}"}}]
            return io.BytesIO(json.dumps({"choices": [{"message": message}]}).encode())
        monkeypatch.setattr(providers, "_chat_open", open_request)

    answer = providers.adapter_for(profile).answer(
        profile, user=None, proceeding=contacts, question=f"Invoice approved? {CONTACT_TEXT}",
        passages=[QUOTE], run_id="synthetic-run",
    )
    assert answer == "Invoice approved."
    assert len(captured) == 2
    for request in captured:
        assert_masked(request)
        assert "[1] EV-0001 v1 p.2" in json.dumps(request)
    assert "records" in json.dumps(captured[-1])
    assert CONTACT_TEXT in QUOTE["quote"]


def test_completion_masks_structured_inputs_only_for_hosted_profiles(contacts, monkeypatch):
    captured = []

    def open_request(request, **kwargs):
        captured.append(json.loads(request.data)["messages"])
        return io.BytesIO(b'{"choices": [{"message": {"content": "Done"}}]}')

    monkeypatch.setattr(providers, "_chat_open", open_request)
    for destination, url in (("hosted_ai", "https://provider.example"), ("local_ai", "http://127.0.0.1:1234")):
        profile = AiProfile(kind="openai_compatible", destination=destination, model_id="synthetic", base_url=url)
        raw = json.dumps({"quote": f"{ADDRESS}\n{UNLISTED}", "website": FIRM_WEBSITE,
                          "email": EMAIL, "instructions": f"{PHONE} · 555.0108 · {LINKED_ADDRESS} · Other Annex",
                          "address": {"city": "Synthetic Glen", "country": "Synthetic Country"}})
        system, prompt = providers.completion_text(profile, contacts, "Invoice approved.", raw)
        providers.adapter_for(profile).complete(profile, system, prompt, max_tokens=100)
    assert_masked(captured[0])
    assert "Other Annex" in json.dumps(captured[0])
    assert json.loads(captured[0][1]["content"])["website"] == contact_details.MASK
    assert "Synthetic Glen" not in json.dumps(captured[0])
    assert "555.0108" not in json.dumps(captured[0])
    assert captured[1][1]["content"] == raw


def test_masking_recognizes_unrecorded_contacts_without_disturbing_the_next_paragraph():
    value = (
        "ADDRESS FOR SERVICE\nUnusual Building\nSynthetic City BC\n"
        "Email: contact @ synthetic.example\n"
        "Telephone: 555-0108\n"
        "6. In 2026 the Supreme Court gave reasons."
    )
    masked = contact_details.GENERIC.text(value)
    assert "Unusual Building" not in masked
    assert "Synthetic City" not in masked
    assert "synthetic.example" not in masked
    assert "555-0108" not in masked
    assert masked.endswith("6. In 2026 the Supreme Court gave reasons.")


def test_hosted_mcp_masks_reply_and_fails_closed(contacts, django_user_model, monkeypatch):
    user = django_user_model.objects.create_user(username="synthetic")
    monkeypatch.setattr(providers.tool_service, "dispatch_tool", lambda *a, **k: {"records": [QUOTE]})
    request = {"id": 1, "method": "tools/call", "params": {"name": "search_case", "arguments": {}}}
    for destination in ("hosted_ai", "local_ai"):
        token, _ = McpToken.mint(name=f"mcp-{destination}", created_by=user, destination=destination, proceeding=contacts)
        response = mcp_server.handle_jsonrpc_message(request, authenticated_token=token)
        result = json.loads(response["result"]["content"][0]["text"])
        if destination == "hosted_ai":
            assert_masked(result)
            hosted = token
        else:
            assert result == {"records": [QUOTE]}

    def unavailable(*args):
        raise RuntimeError(CONTACT_TEXT)

    monkeypatch.setattr(contact_details, "for_case", unavailable)
    response = mcp_server.handle_jsonrpc_message(request, authenticated_token=hosted)
    assert response["error"]["code"] == -32603
    assert "result" not in response
    assert CONTACT_TEXT not in str(response)


def test_masking_failure_stops_provider_before_transport(contacts, monkeypatch):
    profile = AiProfile(kind="openai", destination="hosted_ai", model_id="synthetic")

    def unavailable(*args):
        raise RuntimeError(CONTACT_TEXT)

    monkeypatch.setattr(contact_details, "for_case", unavailable)
    monkeypatch.setattr(providers.OpenAiAdapter, "_make_client", lambda *args: pytest.fail("provider called"))
    with pytest.raises(providers.ProviderError, match="request was stopped"):
        providers.adapter_for(profile).answer(
            profile, user=None, proceeding=contacts, question=CONTACT_TEXT, passages=[QUOTE], run_id="synthetic-run",
        )


def test_managed_cli_gets_masked_prompt_and_review_reasons(contacts, django_user_model, monkeypatch, tmp_path):
    user = django_user_model.objects.create_user(username="synthetic")
    run = AgentRun.objects.create(proceeding=contacts, user=user, agent_id="claude", run_id="synthetic-mask",
                                  prompt=f"Find the invoice. {CONTACT_TEXT}")
    monkeypatch.setattr(agent_runner.rejections, "prompt_block", lambda case: f"Review reason: {CONTACT_TEXT}")
    monkeypatch.setattr(agent_runner.agent_runtime, "prepare_run_scratch", lambda _run: tmp_path)
    monkeypatch.setattr(agent_runner.agent_runtime, "cleanup_run_scratch", lambda *args, **kwargs: None)
    prompts = []

    def capture(_agent_id, _run_id, **kwargs):
        prompts.append(kwargs["prompt"])
        raise agent_runner.agent_launch.AgentLaunchRefused("Synthetic launch intercepted")

    monkeypatch.setattr(agent_runner.agent_runtime, "build_cli_launch_spec", capture)
    agent_runner.run_agent_task(run.pk, binary_override="/synthetic/claude")
    run.refresh_from_db()
    assert run.status == AgentRun.Status.REFUSED
    assert len(prompts) == 1 and "Review reason" in prompts[0] and "Find the invoice" in prompts[0]
    assert_masked(prompts[0])
    assert CONTACT_TEXT in run.prompt
