"""The local AI adapter (Ollama / OpenAI-compatible / Hermes), the choice of adapter, and Q&A.

The hosted adapters are in ``provider_openai.py``, ``provider_anthropic.py`` and ``gemini.py``; what they share is in
``provider_base.py``. Import from here."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
import uuid
from collections.abc import Collection
from typing import Any

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.cases.models import Proceeding

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import answer_sources, item_text, selection_answer
from caseorg_core.ai.services import left_out, local_schema, model_catalog
from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services import tools as tool_service  # noqa: F401 - reached through this module

from .provider_base import (  # noqa: F401
    MAX_TOOL_ROUNDS, SYSTEM_PROMPT, TOOL_NOT_ALLOWED, _DEFAULT_KEY_NAMES, BaseAdapter, ProviderError,
    _allow_set, _anthropic_tool_specs, _chat_completions_tool_specs, _check_completion, _dispatch,
    _format_passages_for_prompt, _hosted, _key_probe_detail, _openai_tool_specs, _required_key, _resolve_key,
    _thinks_by_default, _tool_definitions, chat_base, completion_text, hosted_content, key_name,
    profile_with_overrides,
)
from .provider_openai import OpenAiAdapter
from .provider_anthropic import AnthropicAdapter, _anthropic_create, _raise_if_declined  # noqa: F401

log = logging.getLogger(__name__)

# A question about chosen items reads all their text when it fits this (about 3,000 tokens); longer: best passages.
SCOPED_MAX_PASSAGES = 24
SCOPED_MAX_CHARS = 12000


def _validate_citations(
    user, proceeding: Proceeding, answer: str, passages: list[dict[str, Any]], destination: str,
    *, numbered_count: int, matched: set[int] | None,
) -> list[dict[str, Any]]:
    """Build validated citations referencing only permitted passages that back the answer."""
    cited = answer_sources.citations(answer, passages, numbered_count=numbered_count, matched=matched)
    visible = ai_scope.filter_citations(user, proceeding, cited, destination=destination)
    if len(visible) != len(cited):
        raise ProviderError("Access to a source changed while the answer was being prepared. Ask again.")
    return visible


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Never relay prompts or authorization headers through a proxy or redirect.
_chat_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect()).open


def _local_chat(profile: AiProfile, messages: list[dict[str, Any]], *, max_tokens: int, timeout: float,
                json_schema: dict | None = None, cpu_threads: int | None = None) -> str:
    """POST one chat request to a local Ollama / OpenAI-compatible server; never falls back to a hosted one."""
    base = chat_base(profile)
    if not base:
        raise ProviderError("Local profile has no base_url configured.", AiQuestion.Status.PROVIDER_ERROR)
    headers = {"Content-Type": "application/json"}
    key, _source = _resolve_key(profile)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    effort = model_catalog.normalize_reasoning_effort(getattr(profile, "reasoning_effort", ""))
    if profile.kind == AiProfile.Kind.LOCAL_OLLAMA:
        url = f"{base}/api/chat"
        payload: dict[str, Any] = {"model": profile.model_id, "messages": messages, "stream": False,
                                   "options": {"num_predict": max_tokens, "temperature": 0.2}}
        if cpu_threads is not None:
            payload["options"]["num_thread"] = cpu_threads
        if json_schema is not None:
            payload["format"] = json_schema
            payload["options"]["temperature"] = 0
        if effort:
            payload["think"] = True
        elif _thinks_by_default(profile):
            payload["think"] = False
    else:
        url = f"{base}/v1/chat/completions" if not base.endswith("/v1") else f"{base}/chat/completions"
        payload = {"model": profile.model_id, "messages": messages, "temperature": 0.2, "max_tokens": max_tokens}
        if effort and profile.kind == AiProfile.Kind.OPENAI_COMPATIBLE:
            payload["reasoning_effort"] = effort
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with _chat_open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ProviderError(f"Authentication rejected by {base} (HTTP {exc.code}).", AiQuestion.Status.AUTH_ERROR) from exc
        raise ProviderError(f"Provider HTTP error {exc.code} from {base}.", AiQuestion.Status.PROVIDER_ERROR) from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise ProviderError(f"Could not reach local provider at {base}: {exc}", AiQuestion.Status.PROVIDER_ERROR) from exc
    _check_completion(body)
    if isinstance(body.get("message"), dict) and "content" in body["message"]:
        return str(body["message"]["content"] or "").strip()
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") or {}
        return str(msg.get("content") or "").strip()
    raise ProviderError("Unexpected response format from local provider.", AiQuestion.Status.PROVIDER_ERROR)


class LocalCompatibleAdapter(BaseAdapter):
    """Ollama, OpenAI-compatible local server, or Nous Hermes local inference endpoint.

    Never makes hosted fallback requests when ``profile.destination == "local_ai"``.
    """

    def probe(self, profile: AiProfile) -> dict[str, Any]:
        try:
            base = chat_base(profile)
        except ProviderError as exc:
            return {"ok": False, "reachable": False, "detail": str(exc), "models": []}
        if not base:
            return {
                "ok": False,
                "reachable": False,
                "supports_chat": False,
                "supports_tools": False,
                "supports_embeddings": False,
                "models": [],
                "detail": "No base_url configured.",
            }
        timeout = min(profile.timeout_s or 10, 15)
        if profile.kind == AiProfile.Kind.LOCAL_OLLAMA:
            url = f"{base}/api/tags"
        else:
            url = f"{base}/v1/models" if not base.endswith("/v1") else f"{base}/models"

        req = urllib.request.Request(url, method="GET")
        try:
            with _chat_open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            return {
                "ok": False,
                "reachable": False,
                "supports_chat": False,
                "supports_tools": False,
                "supports_embeddings": False,
                "models": [],
                "detail": f"Probe failed: {exc}",
            }

        models: list[str] = []
        if isinstance(data.get("models"), list):
            models = [m.get("name", "") for m in data["models"] if isinstance(m, dict) and m.get("name")]
        elif isinstance(data.get("data"), list):
            models = [m.get("id", "") for m in data["data"] if isinstance(m, dict) and m.get("id")]

        return {
            "ok": True,
            "reachable": True,
            "supports_chat": True,
            "supports_tools": profile.supports_tools,
            "supports_embeddings": bool(profile.supports_embeddings and profile.embedding_model_id),
            "models": models[:50],
            "detail": f"Connected to {base} ({len(models)} model(s) listed).",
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
        base = chat_base(profile)
        if not base:
            raise ProviderError("Local profile has no base_url configured.", AiQuestion.Status.PROVIDER_ERROR)

        if _hosted(profile):
            question, passages = hosted_content(proceeding, [question, passages])
        context_block = _format_passages_for_prompt(passages)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Case passages:\n{context_block}\n\nQuestion: {question}"},
        ]
        timeout = profile.timeout_s or 60
        headers = {"Content-Type": "application/json"}
        key, _source = _resolve_key(profile)
        if key:
            headers["Authorization"] = f"Bearer {key}"

        allowed = _allow_set(allowed_tools)
        tool_specs = _chat_completions_tool_specs(allowed) if profile.supports_tools else []
        is_ollama = profile.kind == AiProfile.Kind.LOCAL_OLLAMA
        if is_ollama:
            url = f"{base}/api/chat"
        else:
            url = f"{base}/v1/chat/completions" if not base.endswith("/v1") else f"{base}/chat/completions"

        last_content = ""
        effort = model_catalog.normalize_reasoning_effort(getattr(profile, "reasoning_effort", ""))
        for _ in range(MAX_TOOL_ROUNDS):
            if is_ollama:
                payload: dict[str, Any] = {
                    "model": profile.model_id,
                    "messages": messages,
                    "stream": False,
                }
                if effort:
                    payload["think"] = True
                elif _thinks_by_default(profile):
                    payload["think"] = False
            else:
                payload = {
                    "model": profile.model_id,
                    "messages": messages,
                    "temperature": 0.1,
                }
                if effort and profile.kind == AiProfile.Kind.OPENAI_COMPATIBLE:
                    payload["reasoning_effort"] = effort
            if tool_specs:
                payload["tools"] = tool_specs

            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
            )
            try:
                with _chat_open(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise ProviderError(
                        f"Authentication rejected by {base} (HTTP {exc.code}).", AiQuestion.Status.AUTH_ERROR
                    ) from exc
                raise ProviderError(
                    f"Provider HTTP error {exc.code} from {base}.", AiQuestion.Status.PROVIDER_ERROR
                ) from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                raise ProviderError(
                    f"Could not reach local provider at {base}: {exc}", AiQuestion.Status.PROVIDER_ERROR
                ) from exc

            _check_completion(body)
            # Extract assistant message from either Ollama or OpenAI-compatible response shape
            msg: dict[str, Any] | None = None
            if isinstance(body.get("message"), dict):
                msg = body["message"]
            else:
                choices = body.get("choices")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    candidate = choices[0].get("message")
                    if isinstance(candidate, dict):
                        msg = candidate
            if msg is None:
                raise ProviderError("Unexpected response format from local provider.", AiQuestion.Status.PROVIDER_ERROR)

            last_content = str(msg.get("content") or "").strip()
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls or not profile.supports_tools:
                return last_content

            messages.append(msg)
            for idx, call in enumerate(tool_calls):
                fn = call.get("function") if isinstance(call, dict) else {}
                fn = fn if isinstance(fn, dict) else {}
                name = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                if isinstance(raw_args, dict):
                    args = raw_args
                elif isinstance(raw_args, str):
                    try:
                        parsed = json.loads(raw_args) if raw_args else {}
                        args = parsed if isinstance(parsed, dict) else {}
                    except json.JSONDecodeError:
                        args = {}
                else:
                    args = {}

                result = _dispatch(
                    name,
                    args,
                    allowed,
                    user=user,
                    proceeding=proceeding,
                    destination=profile.destination,
                    run_id=run_id,
                    provider_name=profile.name,
                    model_id=profile.model_id,
                )
                tool_msg: dict[str, Any] = {
                    "role": "tool",
                    "content": json.dumps(result, ensure_ascii=False),
                }
                call_id = call.get("id") if isinstance(call, dict) else None
                if not is_ollama:
                    tool_msg["tool_call_id"] = str(call_id or f"call_{idx}")
                elif call_id:
                    tool_msg["tool_call_id"] = str(call_id)
                messages.append(tool_msg)

        raise ProviderError("Local AI exceeded maximum tool-calling rounds.")

    def complete(self, profile: AiProfile, system: str, prompt: str, *, max_tokens: int,
                 timeout: float | None = None, json_schema: dict | None = None, cpu_threads: int | None = None) -> str:
        system, prompt = completion_text(profile, None, system, prompt)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        return _local_chat(profile, messages, max_tokens=max_tokens, timeout=timeout or profile.timeout_s or 60,
                           json_schema=json_schema, cpu_threads=cpu_threads)


def adapter_for(profile: AiProfile) -> BaseAdapter:
    if profile.kind == AiProfile.Kind.OPENAI:
        return OpenAiAdapter()
    if profile.kind == AiProfile.Kind.ANTHROPIC:
        return AnthropicAdapter()
    if profile.kind == AiProfile.Kind.GEMINI:
        from .gemini import GeminiAdapter

        return GeminiAdapter()
    return LocalCompatibleAdapter()


def probe_profile(profile: AiProfile) -> dict[str, Any]:
    return adapter_for(profile).probe(profile)


def _resolve_profile(profile: AiProfile | None) -> tuple[AiProfile | None, str | None, str | None]:
    """Return (profile, error_status, error_detail) after checking availability and hosted credentials."""
    if profile is None:
        profile = (
            AiProfile.objects.filter(enabled=True, is_default=True).first()
            or AiProfile.objects.filter(enabled=True).first()
        )
    if profile is None:
        return None, AiQuestion.Status.PROVIDER_ERROR, "No enabled AI profile is configured."
    if not profile.enabled:
        return profile, AiQuestion.Status.PROVIDER_ERROR, f"AI profile {profile.name!r} is disabled."
    if profile.kind in AiProfile.HOSTED_ONLY_KINDS:
        try:
            adapter_for(profile)._get_key(profile)  # type: ignore[attr-defined]
        except ProviderError as exc:
            return profile, exc.status_code, str(exc)
    return profile, None, None


def _finish_question(
    q: AiQuestion,
    *,
    status: str,
    answer: str = "",
    citations: list[dict[str, Any]] | None = None,
    error_detail: str = "",
) -> AiQuestion:
    q.status = status
    q.answer = answer
    q.citations = citations if citations is not None else []
    q.error_detail = error_detail
    q.finished_at = timezone.now()
    q.save(update_fields=["status", "answer", "citations", "error_detail", "finished_at", "left_out"])
    return q


def _retry_local_answer(text, passages, tool_sources):
    """Retry an empty reply or a claimed citation that cannot be resolved."""
    if not answer_sources.clean_answer(text):
        return True
    if answer_sources.clean_answer(text, strip_references=True) == text.strip():
        return False
    entries = answer_sources.citations(text, passages + tool_sources, numbered_count=len(passages))
    return not any(entry["cited"] for entry in entries)


def _check_retry_access(q, profile, passages):
    if not AiProfile.objects.filter(pk=profile.pk, enabled=True, kind=profile.kind, model_id=profile.model_id,
                                    destination=profile.destination, base_url=profile.base_url).exists():
        raise ProviderError("The AI service changed while answering. Ask again.")
    q.user.refresh_from_db(fields=["is_active"])
    if not q.user.is_active or ai_scope.filter_ranked_passages(
        q.user, q.proceeding, passages, profile.destination,
    ) != passages:
        raise ProviderError("Access to a source changed while answering. Ask again.")


def _execute_question(q: AiQuestion) -> AiQuestion:
    """Run destination-scoped retrieval, invoke the AI profile, validate citations, and persist results on ``q``."""
    if not q.user.is_active:
        return _finish_question(q, status=AiQuestion.Status.PROVIDER_ERROR,
                                error_detail="The requesting account is no longer active.")
    if not q.profile or q.requested_destination != q.profile.destination:
        return _finish_question(q, status=AiQuestion.Status.PROVIDER_ERROR,
                                error_detail="The selected AI service changed or was removed. Ask again from the AI tab.")
    profile, err_status, err_detail = _resolve_profile(q.profile)
    if err_status is not None or profile is None:
        return _finish_question(q, status=err_status or AiQuestion.Status.PROVIDER_ERROR, error_detail=err_detail or "")

    effective_profile = profile_with_overrides(
        profile,
        model_id=q.model_id or None,
        reasoning_effort=q.reasoning_effort or None,
        fast_mode=bool(q.fast_mode),
    )
    if q.model_id and q.model_id != effective_profile.model_id:
        q.model_id = effective_profile.model_id
        q.save(update_fields=["model_id"])
    destination = effective_profile.destination
    adapter = adapter_for(effective_profile)

    passages: list[dict[str, Any]] = []
    whole = []
    partial = False
    if q.scope_labels:
        # About chosen items: read them from the start when they fit, so "summarise this" sees all of it.
        whole, complete = item_text.ordered_passages(
            q.user, q.proceeding, q.scope_labels, destination,
            max_passages=SCOPED_MAX_PASSAGES, max_chars=SCOPED_MAX_CHARS,
        )
        partial = not complete or len({p["label"] for p in whole}) < len(set(q.scope_labels))
        whole, unread = left_out.split(whole)
        if complete or q.question.casefold().startswith("summarise the selected material"):
            passages, q.left_out = whole, unread
    if not passages and not q.left_out:
        passages, q.left_out = left_out.retrieve(lambda limit: embedding_service.hybrid_retrieve(
            q.user,
            q.proceeding,
            q.question,
            destination=destination,
            limit=limit,
            profile=effective_profile,
            labels=q.scope_labels or None,
        ), 8)
        if not passages and q.scope_labels:
            passages, q.left_out = whole, left_out.places(q.left_out + unread)
    if not passages and q.left_out:
        return _finish_question(q, status=AiQuestion.Status.NO_RESULTS, error_detail=left_out.NO_ANSWER)
    if not passages:
        where = f"in {', '.join(q.scope_labels[:5])}{'…' if len(q.scope_labels) > 5 else ''}" if q.scope_labels else "in the current proceeding"
        return _finish_question(
            q,
            status=AiQuestion.Status.NO_RESULTS,
            error_detail=f"No permitted passages matched this question {where}.",
        )

    run_id = f"q-{q.id or uuid.uuid4().hex[:12]}"
    from . import sent

    sent.record(
        q.user,
        effective_profile,
        "question",
        proceeding=q.proceeding,
        run_id=run_id,
        question=True,
        detail={"passages": len(passages), "reasoning_effort": effective_profile.reasoning_effort},
    )
    question = q.question + ("\nOnly excerpts are available. Limit the answer to these excerpts." if partial else "")
    if q.left_out:
        question += left_out.ASK
    matched, missed = None, False
    local_preset = local_schema.enabled(effective_profile)
    try:
        with answer_sources.collecting() as tool_sources, left_out.collecting() as unread_by_tools:
            structured = local_preset and bool(q.scope_labels)
            if not structured:
                answer_text = adapter.answer(
                    effective_profile, user=q.user, proceeding=q.proceeding, question=question,
                    passages=passages, run_id=run_id, allowed_tools=[] if q.scope_labels else None,
                )
                if local_preset and _retry_local_answer(answer_text, passages, tool_sources):
                    # One text-only retry. Do not repeat tools or send newly retrieved evidence.
                    _check_retry_access(q, profile, passages)
                    structured = True
            if structured:
                try:
                    answer_text, matched, missed = selection_answer.generate(
                        adapter, effective_profile, question, passages, selected=bool(q.scope_labels),
                    )
                except ValueError:
                    raise ProviderError("The AI did not return a readable answer and source list.") from None
    except ProviderError as exc:
        return _finish_question(q, status=exc.status_code, error_detail=str(exc))

    if unread_by_tools:
        # A look-up without a document of its own is still said in the answer, only without a link.
        q.left_out = left_out.places(q.left_out + [p for p in unread_by_tools if p])
    answer_text = answer_sources.clean_answer(answer_text, strip_references=matched is not None)
    if not answer_text:
        return _finish_question(q, status=AiQuestion.Status.PROVIDER_ERROR,
                                error_detail="The AI returned no answer beyond source references. Ask again.")
    try:
        citations = _validate_citations(q.user, q.proceeding, answer_text, passages + tool_sources, destination,
                                        numbered_count=len(passages), matched=matched)
    except ProviderError as exc:
        return _finish_question(q, status=exc.status_code, error_detail=str(exc))
    if not any(c.get("cited") for c in citations):
        answer_text = "No source link could be verified for this answer. Check the original material.\n\n" + answer_text
    elif missed:
        answer_text = "Some quotes could not be matched to a single passage. Check the original material.\n\n" + answer_text
    if partial:
        answer_text = "Only part of the selection was read.\n\n" + answer_text
    if q.left_out or unread_by_tools:
        answer_text = f"{left_out.ANSWER}\n\n{answer_text}"
    return _finish_question(q, status=AiQuestion.Status.OK, answer=answer_text, citations=citations)


def run_question_task(question_id: int) -> None:
    """Django Q worker task: claim a queued AiQuestion, run provider call, and persist the outcome."""
    claimed = AiQuestion.objects.filter(
        id=question_id, status=AiQuestion.Status.QUEUED
    ).update(status=AiQuestion.Status.RUNNING, started_at=timezone.now())
    if not claimed:
        return

    q = AiQuestion.objects.select_related("proceeding", "profile", "user").get(id=question_id)
    try:
        _execute_question(q)
    except Exception:  # noqa: BLE001 - worker must always record a terminal state
        log.exception("AI question %s failed unexpectedly", question_id)
        _finish_question(
            q,
            status=AiQuestion.Status.PROVIDER_ERROR,
            error_detail="Question failed unexpectedly in the background worker.",
        )


def enqueue_question(
    user,
    proceeding: Proceeding,
    question: str,
    *,
    profile: AiProfile | None = None,
    model_id: str = "",
    reasoning_effort: str = "",
    fast_mode: bool = False,
    scope_labels: list[str] | None = None,
) -> AiQuestion:
    """Validate profile/credentials, persist a queued AiQuestion, and enqueue it on Django Q.

    ``scope_labels`` limits the question to those evidence items (empty: the whole case).
    """
    labels = list(dict.fromkeys(str(label).strip() for label in (scope_labels or []) if str(label).strip()))[:200]
    question_text = (question or "").strip()
    clean_model = (model_id or "").strip()[:200]
    clean_effort = model_catalog.normalize_reasoning_effort(reasoning_effort)
    profile, err_status, err_detail = _resolve_profile(profile)
    if err_status is not None or profile is None:
        now = timezone.now()
        return AiQuestion.objects.create(
            proceeding=proceeding,
            profile=profile,
            user=user,
            model_id=clean_model,
            reasoning_effort=clean_effort,
            fast_mode=bool(fast_mode),
            question=question_text,
            requested_destination=profile.destination if profile else None,
            scope_labels=labels,
            answer="",
            citations=[],
            status=err_status or AiQuestion.Status.PROVIDER_ERROR,
            error_detail=err_detail or "",
            started_at=now,
            finished_at=now,
        )

    eff_fast = bool(fast_mode and model_catalog.supports_fast_mode(profile.kind, clean_model or profile.model_id))
    q = AiQuestion.objects.create(
        proceeding=proceeding,
        profile=profile,
        user=user,
        model_id=model_catalog.current_model_id(profile.kind, clean_model or profile.model_id),
        reasoning_effort=clean_effort or profile.reasoning_effort,
        fast_mode=eff_fast,
        question=question_text,
        requested_destination=profile.destination,
        scope_labels=labels,
        answer="",
        citations=[],
        status=AiQuestion.Status.QUEUED,
        error_detail="",
    )
    timeout = max(profile.timeout_s or 60, 600)
    transaction.on_commit(
        lambda: async_task(
            "caseorg_core.ai.services.providers.run_question_task",
            q.id,
            task_name=f"ai-question-{q.id}",
            timeout=timeout,
        )
    )
    return q
