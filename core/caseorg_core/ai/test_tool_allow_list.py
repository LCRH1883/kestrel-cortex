"""Each provider adapter offers and runs only the tools allowed for the run."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

from caseorg_core.ai.tests import ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers as provider_service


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
                                "arguments": json.dumps({"label": "EV-9501", "version": "1", "page": "1"}),
                            },
                        },
                    ],
                }
            })
        return _FakeResp({"message": {"role": "assistant", "content": "Verified with EV-9501."}})

    monkeypatch.setattr(provider_service, "_chat_open", fake_urlopen)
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
