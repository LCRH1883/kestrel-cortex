"""Thinking settings per Claude generation, and a declined request reported as an error."""

from types import SimpleNamespace

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import model_catalog, providers


@pytest.mark.parametrize("model_id", [
    "claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-1", "claude-sonnet-4-20250514",
    "claude-3-7-sonnet-latest", "anthropic.claude-haiku-4-5", "claude-opus-4-5@20251101",
])
def test_older_models_keep_a_thinking_budget(model_id):
    assert model_catalog.anthropic_uses_budget(model_id)
    opts = model_catalog.anthropic_request_options(model_id, "high", 1024)
    assert opts == {"max_tokens": 16384 + 1024, "thinking": {"type": "enabled", "budget_tokens": 16384}}
    assert model_catalog.anthropic_request_options(model_id, "", 1024) == {"max_tokens": 1024}


@pytest.mark.parametrize("model_id", [
    "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-4-6", "claude-sonnet-4-6",
    "claude-opus-4-8", "anthropic.claude-opus-5-5",
])
def test_newer_models_take_adaptive_thinking_and_an_effort(model_id):
    assert not model_catalog.anthropic_uses_budget(model_id)
    opts = model_catalog.anthropic_request_options(model_id, "low", 1024)
    assert opts == {"max_tokens": 16000, "thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}}
    assert model_catalog.anthropic_request_options(model_id, None, 32000)["max_tokens"] == 32000


@pytest.mark.parametrize("model_id, cap", [
    ("claude-opus-5-5", 16000), ("claude-haiku-5-5", 16000), ("anthropic.claude-sonnet-5-5", 16000),
    ("claude-opus-4-6", 1024), ("claude-sonnet-4-6", 1024), ("my-proxy-model", 1024),
])
def test_no_effort_keeps_the_cap_unless_the_model_always_thinks(model_id, cap):
    assert model_catalog.anthropic_request_options(model_id, "", 1024) == {"max_tokens": cap}


def test_xhigh_becomes_max_on_claude_4_6_only():
    assert model_catalog.anthropic_request_options("claude-sonnet-4-6", "xhigh", 1)["output_config"] == {"effort": "max"}
    assert model_catalog.anthropic_request_options("claude-opus-5-5", "xhigh", 1)["output_config"] == {"effort": "xhigh"}


def test_catalogue_offers_current_models():
    anth = model_catalog.PROVIDER_MODEL_CATALOG["anthropic"]
    assert anth["models"][0] == "claude-opus-5-5"
    assert "xhigh" in anth["reasoning_efforts"]
    assert model_catalog.supports_fast_mode("claude", "claude-opus-5-5")
    assert not model_catalog.supports_fast_mode("claude", "claude-sonnet-5-5")
    assert model_catalog.supports_fast_mode("anthropic", "claude-opus-5-5")
    assert not model_catalog.supports_fast_mode("anthropic", "claude-sonnet-5-5")


def test_a_declined_request_is_an_error_not_an_empty_answer(monkeypatch):
    profile = AiProfile(name="Claude", kind=AiProfile.Kind.ANTHROPIC, model_id="claude-opus-5-5")
    declined = SimpleNamespace(stop_reason="refusal", content=[])
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: declined))
    monkeypatch.setattr(providers.AnthropicAdapter, "_make_client", lambda self, p: client)
    with pytest.raises(providers.ProviderError, match="declined"):
        providers.AnthropicAdapter().complete(profile, "sys", "hi", max_tokens=200)


def _recording_client(calls):
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ok")])
    plain = SimpleNamespace(create=lambda **kw: calls.append(("plain", kw)) or reply)
    beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: calls.append(("beta", kw)) or reply))
    return SimpleNamespace(messages=plain, beta=beta)


def test_fast_mode_sends_speed_fast_for_opus_5_5_only(monkeypatch):
    calls: list = []
    monkeypatch.setattr(providers.AnthropicAdapter, "_make_client", lambda self, p: _recording_client(calls))
    base = AiProfile(name="Claude", kind=AiProfile.Kind.ANTHROPIC, model_id="claude-sonnet-5-5")

    fast = providers.profile_with_overrides(base, model_id="claude-opus-5-5", fast_mode=True)
    assert providers.AnthropicAdapter().complete(fast, "sys", "hi", max_tokens=200) == "ok"
    assert calls[-1][0] == "beta" and calls[-1][1]["speed"] == "fast"
    assert calls[-1][1]["model"] == "claude-opus-5-5"

    # Fast mode asked for on a model without it: an ordinary request.
    not_fast = providers.profile_with_overrides(base, fast_mode=True)
    providers.AnthropicAdapter().complete(not_fast, "sys", "hi", max_tokens=200)
    assert calls[-1][0] == "plain" and "speed" not in calls[-1][1]

    providers.AnthropicAdapter().complete(base, "sys", "hi", max_tokens=200)
    assert calls[-1][0] == "plain"
