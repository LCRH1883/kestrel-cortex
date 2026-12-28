"""The Anthropic adapter (Messages API)."""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import model_catalog

from .provider_base import (
    MAX_TOOL_ROUNDS, SYSTEM_PROMPT, BaseAdapter, ProviderError, _allow_set, _anthropic_tool_specs,
    _check_completion, _dispatch, _format_passages_for_prompt, _key_probe_detail, _required_key, hosted_content,
)


class AnthropicAdapter(BaseAdapter):
    """Official Anthropic Python SDK using Messages API with client-side tool use."""

    def _get_key(self, profile: AiProfile) -> str:
        return _required_key(profile, "Anthropic")

    def _make_client(self, profile: AiProfile):
        import anthropic

        key = self._get_key(profile)
        return anthropic.Anthropic(api_key=key, timeout=profile.timeout_s or 60)

    def probe(self, profile: AiProfile) -> dict[str, Any]:
        try:
            self._get_key(profile)
        except ProviderError as exc:
            return {
                "ok": False,
                "reachable": False,
                "supports_chat": False,
                "supports_tools": True,
                "supports_embeddings": False,
                "models": [],
                "detail": str(exc),
            }
        return {
            "ok": True,
            "reachable": True,
            "supports_chat": True,
            "supports_tools": True,
            "supports_embeddings": False,
            "models": [profile.model_id],
            "detail": _key_probe_detail(profile, "Anthropic"),
        }

    def answer(
        self,
        profile: AiProfile,
        *,
        user,
        proceeding: Proceeding,
        question: str,
        passages: list[dict[str, Any]],
        run_id: str,
        allowed_tools: Collection[str] | None = None,
    ) -> str:
        question, passages = hosted_content(proceeding, [question, passages])
        client = self._make_client(profile)
        context_block = _format_passages_for_prompt(passages)
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": f"Case passages (hosted-eligible only):\n{context_block}\n\nQuestion: {question}"}
        ]
        allowed = _allow_set(allowed_tools)
        tools = _anthropic_tool_specs(allowed) if profile.supports_tools else None
        options = model_catalog.anthropic_request_options(
            profile.model_id, getattr(profile, "reasoning_effort", ""), 1024)

        try:
            for _ in range(MAX_TOOL_ROUNDS):
                kwargs: dict[str, Any] = {
                    "model": profile.model_id,
                    "system": SYSTEM_PROMPT,
                    "messages": messages,
                    **options,
                }
                if tools:
                    kwargs["tools"] = tools
                resp = _anthropic_create(client, profile, kwargs)
                _raise_if_declined(resp)

                blocks = getattr(resp, "content", None) or []
                tool_uses = [b for b in blocks if getattr(b, "type", None) == "tool_use"]
                if not tool_uses:
                    text_parts = [str(b.text) for b in blocks if getattr(b, "type", None) == "text" and getattr(b, "text", None)]
                    return "\n".join(text_parts).strip()

                messages.append({"role": "assistant", "content": blocks})
                tool_results = []
                for tu in tool_uses:
                    result = _dispatch(
                        tu.name,
                        tu.input if isinstance(tu.input, dict) else {},
                        allowed,
                        user=user,
                        proceeding=proceeding,
                        destination=policy.HOSTED_AI,
                        run_id=run_id,
                        provider_name=profile.name,
                        model_id=profile.model_id,
                    )
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": json.dumps(result),
                    })
                messages.append({"role": "user", "content": tool_results})
        except ProviderError:
            raise
        except Exception as exc:
            status = AiQuestion.Status.AUTH_ERROR if "auth" in type(exc).__name__.lower() else AiQuestion.Status.PROVIDER_ERROR
            raise ProviderError(f"Anthropic request failed: {exc}", status) from exc

        raise ProviderError("Anthropic exceeded maximum tool-calling rounds.", AiQuestion.Status.PROVIDER_ERROR)

    def complete(self, profile: AiProfile, system: str, prompt: str, *, max_tokens: int,
                 timeout: float | None = None) -> str:
        system, prompt = hosted_content(None, [system, prompt])
        client = self._make_client(profile)
        kwargs: dict[str, Any] = {
            "model": profile.model_id,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "timeout": timeout or profile.timeout_s or 60,
            **model_catalog.anthropic_request_options(
                profile.model_id, getattr(profile, "reasoning_effort", ""), max_tokens),
        }
        try:
            resp = _anthropic_create(client, profile, kwargs)
            _raise_if_declined(resp)
        except ProviderError:
            raise
        except Exception as exc:
            status = AiQuestion.Status.AUTH_ERROR if "auth" in type(exc).__name__.lower() else AiQuestion.Status.PROVIDER_ERROR
            raise ProviderError(f"Anthropic request failed: {exc}", status) from exc
        blocks = getattr(resp, "content", None) or []
        return "\n".join(str(b.text) for b in blocks
                         if getattr(b, "type", None) == "text" and getattr(b, "text", None)).strip()


def _anthropic_create(client: Any, profile: Any, kwargs: dict[str, Any]) -> Any:
    """One Messages request; fast mode (``speed: "fast"``, Claude Opus 5.5, twice the price) when it was chosen.

    The installed SDK takes ``speed`` on its beta messages surface (no beta flag is needed for Opus 5.5).
    """
    if getattr(profile, "fast_mode", False) and model_catalog.supports_fast_mode("anthropic", profile.model_id):
        return client.beta.messages.create(**kwargs, speed="fast")
    return client.messages.create(**kwargs)


def _raise_if_declined(resp: Any) -> None:
    """Claude can decline a request (HTTP 200, ``stop_reason: refusal``); say so rather than answer with nothing."""
    _check_completion(resp)
    if getattr(resp, "stop_reason", None) == "refusal":
        raise ProviderError("Claude declined this request.", AiQuestion.Status.PROVIDER_ERROR)
