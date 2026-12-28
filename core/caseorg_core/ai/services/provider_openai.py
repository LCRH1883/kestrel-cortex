"""The OpenAI adapter (Responses API)."""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import model_catalog

from .provider_base import (
    MAX_TOOL_ROUNDS, SYSTEM_PROMPT, BaseAdapter, ProviderError, _allow_set, _check_completion, _dispatch,
    _format_passages_for_prompt, _key_probe_detail, _openai_tool_specs, _required_key, hosted_content,
)


class OpenAiAdapter(BaseAdapter):
    """Official OpenAI Python SDK using the Responses API with local function calling."""

    def _get_key(self, profile: AiProfile) -> str:
        return _required_key(profile, "OpenAI")

    def _make_client(self, profile: AiProfile):
        import openai

        key = self._get_key(profile)
        kwargs: dict[str, Any] = {"api_key": key, "timeout": profile.timeout_s or 60}
        if profile.base_url:
            kwargs["base_url"] = profile.base_url
        return openai.OpenAI(**kwargs)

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
            "supports_embeddings": bool(profile.supports_embeddings),
            "models": [profile.model_id],
            "detail": _key_probe_detail(profile, "OpenAI"),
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
        input_items: list[dict[str, Any]] = [
            {"role": "user", "content": f"Case passages (hosted-eligible only):\n{context_block}\n\nQuestion: {question}"}
        ]
        allowed = _allow_set(allowed_tools)
        tools = _openai_tool_specs(allowed) if profile.supports_tools else None

        effort = model_catalog.openai_reasoning_effort(getattr(profile, "reasoning_effort", ""))
        fast = bool(getattr(profile, "fast_mode", False))
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                kwargs: dict[str, Any] = {
                    "model": profile.model_id,
                    "instructions": SYSTEM_PROMPT,
                    "input": input_items,
                }
                if effort:
                    kwargs["reasoning"] = {"effort": effort}
                if fast:
                    kwargs["service_tier"] = "priority"
                if tools:
                    kwargs["tools"] = tools
                resp = client.responses.create(**kwargs)

                _check_completion(resp)
                output_items = getattr(resp, "output", None) or []
                tool_calls = [item for item in output_items if getattr(item, "type", None) == "function_call"]
                if not tool_calls:
                    text = getattr(resp, "output_text", None)
                    if text:
                        return str(text).strip()
                    parts = []
                    for item in output_items:
                        for content in getattr(item, "content", None) or []:
                            if getattr(content, "text", None):
                                parts.append(str(content.text))
                    return "\n".join(parts).strip()

                for call in tool_calls:
                    raw_args = getattr(call, "arguments", "{}") or "{}"
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except json.JSONDecodeError:
                        parsed_args = {}
                    result = _dispatch(
                        call.name,
                        parsed_args,
                        allowed,
                        user=user,
                        proceeding=proceeding,
                        destination=policy.HOSTED_AI,
                        run_id=run_id,
                        provider_name=profile.name,
                        model_id=profile.model_id,
                    )
                    input_items.append({
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(result),
                    })
        except ProviderError:
            raise
        except Exception as exc:
            status = AiQuestion.Status.AUTH_ERROR if "auth" in type(exc).__name__.lower() else AiQuestion.Status.PROVIDER_ERROR
            raise ProviderError(f"OpenAI request failed: {exc}", status) from exc

        raise ProviderError("OpenAI exceeded maximum tool-calling rounds.", AiQuestion.Status.PROVIDER_ERROR)

    def complete(self, profile: AiProfile, system: str, prompt: str, *, max_tokens: int,
                 timeout: float | None = None) -> str:
        system, prompt = hosted_content(None, [system, prompt])
        client = self._make_client(profile)
        effort = model_catalog.openai_reasoning_effort(getattr(profile, "reasoning_effort", ""))
        fast = bool(getattr(profile, "fast_mode", False))
        kwargs: dict[str, Any] = {
            "model": profile.model_id,
            "instructions": system,
            "input": [{"role": "user", "content": prompt}],
            "max_output_tokens": max_tokens,
            "timeout": timeout or profile.timeout_s or 60,
        }
        if effort:
            kwargs["reasoning"] = {"effort": effort}
        if fast:
            kwargs["service_tier"] = "priority"
        try:
            resp = client.responses.create(**kwargs)
        except ProviderError:
            raise
        except Exception as exc:
            status = AiQuestion.Status.AUTH_ERROR if "auth" in type(exc).__name__.lower() else AiQuestion.Status.PROVIDER_ERROR
            raise ProviderError(f"OpenAI request failed: {exc}", status) from exc
        _check_completion(resp)
        text = getattr(resp, "output_text", None)
        if text:
            return str(text).strip()
        parts = [str(c.text) for item in (getattr(resp, "output", None) or [])
                 for c in (getattr(item, "content", None) or []) if getattr(c, "text", None)]
        return "\n".join(parts).strip()
