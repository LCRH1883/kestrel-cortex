"""Google Gemini through the official ``google-genai`` SDK, next to the OpenAI and Anthropic adapters.

It uses ``generateContent``, which keeps no conversation on Google's side. The newer Interactions API stores every
request for up to 55 days unless told not to (https://aistudio.google.com/docs/interactions), so it is not used.

The SDK has no usage reporting to turn off; it only names itself and its version in a request header. Its settings
from the environment (another address, Google Cloud, another API version) are overridden here, so a request can only
go to the Gemini API with the key the person chose.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.review import policy

from . import model_catalog, providers
from .providers import ProviderError

BASE_URL = "https://generativelanguage.googleapis.com/"
API_VERSION = "v1beta"

BLOCKED = frozenset({"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE", "ESCALATION",
                     "PUP_LIMITED_DISABLED", "MODEL_ARMOR"})
_KEY_REASONS = frozenset({"API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED"})


class GeminiAdapter(providers.BaseAdapter):
    def _get_key(self, profile: AiProfile) -> str:
        return providers._required_key(profile, "Gemini")

    def _make_client(self, profile: AiProfile):
        from google import genai

        return genai.Client(
            api_key=self._get_key(profile),
            vertexai=False,
            http_options={
                "base_url": BASE_URL,
                "api_version": API_VERSION,
                "timeout": _milliseconds(profile.timeout_s),
                "client_args": {"follow_redirects": False},  # never carry a prompt or key to another address
            },
        )

    def probe(self, profile: AiProfile) -> dict[str, Any]:
        """Like the other hosted providers: says whether a key is there. Nothing is sent."""
        try:
            self._get_key(profile)
        except ProviderError as exc:
            ok, detail = False, str(exc)
        else:
            ok, detail = True, providers._key_probe_detail(profile, "Gemini")
        return {
            "ok": ok,
            "reachable": ok,
            "supports_chat": ok,
            "supports_tools": True,
            "supports_embeddings": False,
            "models": [profile.model_id] if ok else [],
            "detail": detail,
        }

    def answer(self, profile: AiProfile, *, user, proceeding, question: str, passages: list[dict[str, Any]],
               run_id: str, allowed_tools: Collection[str] | None = None) -> str:
        from google.genai import types

        question, passages = providers.hosted_content(proceeding, [question, passages])
        context = providers._format_passages_for_prompt(passages)
        prompt = f"Case passages (hosted-eligible only):\n{context}\n\nQuestion: {question}"
        contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]
        allowed = providers._allow_set(allowed_tools)
        config = _config(profile, providers.SYSTEM_PROMPT)
        if profile.supports_tools and (tools := providers._tool_definitions(allowed)):
            config["tools"] = [types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t["name"], description=t["description"],
                                          parameters_json_schema=t["inputSchema"])
                for t in tools
            ])]
        with self._make_client(profile) as client:
            for _ in range(providers.MAX_TOOL_ROUNDS):
                reply = _checked(_generate(client, profile, contents, config))
                parts = reply.parts or []
                calls = [part.function_call for part in parts if part.function_call]
                if not calls:
                    return _text(parts)
                # Sent back exactly as received: it carries signatures Gemini needs to go on after a tool call.
                contents.append(reply)
                contents.append(types.Content(role="user", parts=[
                    types.Part(function_response=types.FunctionResponse(
                        id=call.id, name=call.name, response=providers._dispatch(
                            call.name or "", dict(call.args or {}), allowed,
                            user=user, proceeding=proceeding, destination=policy.HOSTED_AI, run_id=run_id,
                            provider_name=profile.name, model_id=profile.model_id)))
                    for call in calls
                ]))
        raise ProviderError("Gemini exceeded maximum tool-calling rounds.")

    def complete(self, profile: AiProfile, system: str, prompt: str, *, max_tokens: int,
                 timeout: float | None = None, json_schema: dict | None = None) -> str:
        """``json_schema`` asks for JSON of that shape. As with a local model, the caller still checks the answer."""
        system, prompt = providers.hosted_content(None, [system, prompt])
        config = _config(profile, system)
        config["max_output_tokens"] = model_catalog.gemini_max_tokens(max_tokens)
        if timeout:
            config["http_options"] = {"timeout": _milliseconds(timeout)}
        if json_schema is not None:
            config |= {"response_mime_type": "application/json", "response_json_schema": json_schema}
        with self._make_client(profile) as client:
            return _text(_checked(_generate(client, profile, prompt, config)).parts or [])


def _milliseconds(seconds: float | None) -> int:
    return int((seconds or 60) * 1000)


def _config(profile: AiProfile, system: str) -> dict[str, Any]:
    # The SDK would otherwise be allowed to run Python functions by itself.
    config: dict[str, Any] = {"system_instruction": system, "automatic_function_calling": {"disable": True}}
    level = model_catalog.gemini_thinking_level(profile.model_id, getattr(profile, "reasoning_effort", ""))
    if level:
        config["thinking_config"] = {"thinking_level": level}
    return config


def _generate(client: Any, profile: AiProfile, contents: Any, config: dict[str, Any]) -> Any:
    try:
        return client.models.generate_content(model=profile.model_id, contents=contents, config=config)
    except Exception as exc:  # noqa: BLE001 - every failure becomes a plain message
        raise _problem(exc, profile) from exc


def _checked(response: Any) -> Any:
    """The model's message, or an error for a blocked or unfinished one. A partial answer is never used."""
    blocked = _name(getattr(response.prompt_feedback, "block_reason", None))
    candidate = (response.candidates or [None])[0]
    reason = _name(candidate.finish_reason) if candidate else ""
    if blocked or reason in BLOCKED:
        raise ProviderError(f"Google blocked this request ({(blocked or reason).lower().replace('_', ' ')}). "
                            "Gemini gave no answer. Try another question or another AI provider.")
    if reason == "MAX_TOKENS":
        raise ProviderError(
            "The AI stopped at its reading or reply limit. Try a smaller selection or a shorter question.")
    if candidate is None or candidate.content is None or reason not in ("", "STOP"):
        raise ProviderError("The AI service did not complete the request.")
    return candidate.content


def _text(parts: list[Any]) -> str:
    return "".join(part.text for part in parts if part.text and not part.thought).strip()


def _name(value: Any) -> str:
    name = str(getattr(value, "value", value) or "")
    return "" if name.endswith("_UNSPECIFIED") else name


def _problem(exc: Exception, profile: AiProfile) -> ProviderError:
    # The SDK can use either of two HTTP packages with the same class names.
    kinds = {cls.__name__ for cls in type(exc).__mro__}
    if "TimeoutException" in kinds:
        return ProviderError("Gemini did not answer in time. Try again, or allow more time in the provider's settings.")
    if "TransportError" in kinds:
        return ProviderError("Could not reach Google's Gemini service. Check the internet connection and try again.")
    if "APIError" not in kinds:
        return ProviderError(f"Gemini request failed: {type(exc).__name__}.")
    code, status = getattr(exc, "code", None), str(getattr(exc, "status", "") or "")
    message = str(getattr(exc, "message", "") or "")[:300]
    if code == 401 or _reasons(exc) & _KEY_REASONS or "api key" in message.lower():
        return ProviderError("Google did not accept the Gemini API key. Check or replace it in Settings.",
                             AiQuestion.Status.AUTH_ERROR)
    if code == 403:
        return ProviderError(f"Google refused this request for this API key's project: {message}",
                             AiQuestion.Status.AUTH_ERROR)
    if code == 429 or status == "RESOURCE_EXHAUSTED":
        return ProviderError("The Gemini quota for this API key is used up, or too many requests were sent at once. "
                             "Wait a little, or check the plan and billing in Google AI Studio.")
    if code == 402:
        return ProviderError("The prepaid credit for this Gemini API key is used up. Add credit in Google AI Studio.")
    if code == 404:
        return ProviderError(f"Google has no Gemini model named {profile.model_id!r} for this key. "
                             "Choose another model in the provider's settings.")
    if code == 408 or code == 504:
        return ProviderError("Gemini did not answer in time. Try again, or make the question smaller.")
    if isinstance(code, int) and code >= 500:
        return ProviderError("Google's Gemini service is not available right now. Try again later.")
    return ProviderError(f"Gemini could not handle this request: {message or status or code}")


def _reasons(exc: Exception) -> set[str]:
    body = getattr(exc, "details", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    details = error.get("details") if isinstance(error, dict) else None
    return {str(d.get("reason")) for d in details if isinstance(d, dict)} if isinstance(details, list) else set()
