"""REST API for AI provider profiles, scoped Q&A, durable snippets, embeddings, and MCP tokens."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy
from caseorg_core.transcripts import shown_words

from .models import AiProfile, AiQuestion, McpToken
from .services import embeddings as embedding_service
from .services import key_store, left_out, model_catalog
from .services import providers as provider_service
from .services import scope as ai_scope
from .services import snippets as snippet_service


# ------------------------------------------------------------------ serializers


class AiProfileIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=AiProfile.Kind.choices)
    destination = serializers.ChoiceField(choices=AiProfile.Destination.choices, required=False)
    base_url = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    model_id = serializers.CharField(max_length=200)
    reasoning_effort = serializers.ChoiceField(
        choices=[("", "Default")] + [(e, e) for e in model_catalog.REASONING_EFFORTS],
        required=False,
        allow_blank=True,
        default="",
    )
    embedding_base_url = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    embedding_model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    api_key_env = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    enabled = serializers.BooleanField(required=False, default=True)
    supports_tools = serializers.BooleanField(required=False, default=True)
    supports_embeddings = serializers.BooleanField(required=False, default=False)
    timeout_s = serializers.IntegerField(min_value=1, max_value=600, required=False, default=60)
    is_default = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        current = self.instance
        profile = AiProfile(**{
            field: attrs.get(field, getattr(current, field, ""))
            for field in ("kind", "destination", "base_url", "model_id")
        })
        current_model = model_catalog.current_model_id(profile.kind, profile.model_id)
        if current_model != profile.model_id:
            attrs["model_id"] = profile.model_id = current_model
        profile.enforce_destination()
        if profile.destination == policy.LOCAL_AI and profile.base_url:
            try:
                provider_service.chat_base(profile)
            except provider_service.ProviderError as exc:
                raise serializers.ValidationError({"base_url": str(exc)}) from exc
        return attrs

    def validate_api_key_env(self, value: str) -> str:
        val = value.strip()
        if val and not val.replace("_", "").isalnum():
            raise serializers.ValidationError("api_key_env must be an environment variable name, not a secret value.")
        return val


class ReindexIn(serializers.Serializer):
    profile_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False, allow_null=True)

    def validate(self, attrs):
        if set(self.initial_data) - {"profile_id"}:
            raise serializers.ValidationError("Only profile_id is supported.")
        return attrs


class QuestionIn(serializers.Serializer):
    question = serializers.CharField(max_length=4000)
    profile_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    reasoning_effort = serializers.ChoiceField(
        choices=[("", "Default")] + [(e, e) for e in model_catalog.REASONING_EFFORTS],
        required=False,
        allow_blank=True,
        default="",
    )
    fast_mode = serializers.BooleanField(required=False, default=False)
    destination = serializers.ChoiceField(choices=AiProfile.Destination.choices, required=False)
    # Ask about these evidence items only (the selection); omitted or empty = the whole case.
    labels = serializers.ListField(
        child=serializers.CharField(max_length=64, allow_blank=True), required=False, default=list, max_length=200
    )

    def validate_labels(self, labels):
        if labels and not any(labels):
            raise serializers.ValidationError("Select a valid item or explicitly choose the whole case.")
        return labels


class ProposeSnippetIn(serializers.Serializer):
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=25)
    kind = serializers.ChoiceField(choices=snippet_service.Snippet.Kind.choices, required=False, default="quote")
    explanation = serializers.CharField(max_length=8000, required=False, allow_blank=True, default="")
    topic_tags = serializers.ListField(child=serializers.CharField(max_length=64), required=False, default=list)
    claim_local_id = serializers.CharField(max_length=40, required=False, allow_blank=True, allow_null=True)
    idempotency_key = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    run_id = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    provider_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class ReviewSnippetIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=snippet_service.Snippet.Status.choices, required=False)
    explanation = serializers.CharField(max_length=8000, required=False, allow_blank=True)
    topic_tags = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    expected_revision = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class McpTokenIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    proceeding_code = serializers.SlugField(required=False, allow_blank=True, allow_null=True)
    destination = serializers.ChoiceField(choices=AiProfile.Destination.choices, default=AiProfile.Destination.LOCAL_AI)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)


def _profile_payload(p: AiProfile) -> dict:
    key_name = provider_service.key_name(p)
    key = key_store.state(key_store.provider_slot(key_name), key_name)
    catalog = model_catalog.PROVIDER_MODEL_CATALOG.get(p.kind, {})
    return {
        "id": p.id,
        "name": p.name,
        "kind": p.kind,
        "destination": p.destination,
        "base_url": p.base_url,
        "model_id": p.model_id,
        "reasoning_effort": p.reasoning_effort,
        "models": list(catalog.get("models", ())),
        "supports_reasoning": bool(catalog.get("supports_reasoning", False)),
        "reasoning_efforts": list(catalog.get("reasoning_efforts", ())),
        "supports_fast": bool(catalog.get("supports_fast", False)),
        "fast_models": list(catalog.get("fast_models", ())),
        "fast_label": str(catalog.get("fast_label", "")),
        "embedding_base_url": p.embedding_base_url,
        "embedding_model_id": p.embedding_model_id,
        "api_key_env": p.api_key_env,
        "has_api_key": key["source"] is not None,
        "key": key,
        "enabled": p.enabled,
        "supports_tools": p.supports_tools,
        "supports_embeddings": p.supports_embeddings,
        "can_reindex": embedding_service.local_embedding_profile(p),
        "timeout_s": p.timeout_s,
        "is_default": p.is_default,
        "created_at": p.created_at.isoformat(),
    }


def can_manage_ai_settings(user) -> bool:
    """Permission hook for managing AI providers and MCP tokens.

    Allows any authenticated user in single-user mode (<= 1 active user) or
    staff/superuser accounts, keeping a single gate ready for multi-user mode.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    return get_user_model().objects.filter(is_active=True).count() <= 1


def _require_ai_settings_permission(request: Request) -> Response | None:
    if not can_manage_ai_settings(request.user):
        return Response({"detail": "Staff permission is required to manage AI settings."}, status=403)
    return None


def _question_payload(q: AiQuestion, *, user, proceeding: Proceeding, citations=None) -> dict:
    # Re-filter citations at read time so revoked grants take effect immediately.
    if citations is None:
        citations = ai_scope.filter_citations(user, proceeding, q.citations or [], destination=policy.UI)
    # Whole-case answers saved before tool tracking may contain text from unrecorded reads.
    tracked = citations and all(c.get("sources_complete") for c in citations)
    legacy = q.answer and not q.scope_labels and not tracked
    unavailable = len(citations) != len(q.citations or [])
    answer = q.answer
    if unavailable:
        answer = "Cited source no longer available."
    elif legacy:
        answer = "This older answer has an incomplete source history. Ask the question again."
    return {
        "id": q.id,
        "proceeding": proceeding.code,
        "profile_id": q.profile_id,
        "profile_name": q.profile.name if q.profile_id else None,
        "model_id": q.model_id or (q.profile.model_id if q.profile_id else ""),
        "reasoning_effort": q.reasoning_effort or (q.profile.reasoning_effort if q.profile_id else ""),
        "fast_mode": bool(q.fast_mode),
        "destination": q.requested_destination,
        "question": q.question,
        "scope_labels": [] if unavailable else list(q.scope_labels or []),
        "answer": answer,
        "citations": [] if unavailable or legacy else [
            {key: value for key, value in c.items() if key != "sources_complete"}
            for c in citations if c.get("cited", True)
        ],
        "left_out": [] if unavailable or legacy else left_out.shown(user, proceeding, q.left_out),
        "status": q.status,
        "error_detail": q.error_detail,
        "started_at": q.started_at.isoformat() if q.started_at else None,
        "finished_at": q.finished_at.isoformat() if q.finished_at else None,
        "created_at": q.created_at.isoformat(),
    }


def _token_payload(t: McpToken) -> dict:
    now = timezone.now()
    active = t.revoked_at is None and (t.expires_at is None or t.expires_at > now)
    return {
        "id": t.id,
        "name": t.name,
        "proceeding": t.proceeding.code if t.proceeding_id else None,
        "destination": t.destination,
        "active": active,
        "revoked_at": t.revoked_at.isoformat() if t.revoked_at else None,
        "expires_at": t.expires_at.isoformat() if t.expires_at else None,
        "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
        "created_by": t.created_by.username,
        "created_at": t.created_at.isoformat(),
    }


# ------------------------------------------------------------------ profiles


@api_view(["GET", "POST"])
def profiles(request: Request) -> Response:
    if request.method == "GET":
        return Response([_profile_payload(p) for p in AiProfile.objects.all()])

    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied

    form = AiProfileIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    try:
        with transaction.atomic():
            if data.get("is_default"):
                AiProfile.objects.filter(is_default=True).update(is_default=False)
            profile = AiProfile.objects.create(**data)
    except IntegrityError:
        return Response({"detail": f"An AI profile named {data['name']!r} already exists."}, status=409)
    _audit_settings(request, "profile_added", profile, data)
    return Response(_profile_payload(profile), status=201)


@api_view(["PATCH", "DELETE"])
def profile_detail(request: Request, profile_id: int) -> Response:
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied

    profile = get_object_or_404(AiProfile, id=profile_id)
    if request.method == "DELETE":
        _audit_settings(request, "profile_deleted", profile, {})
        profile.delete()
        _remove_unused_key(provider_service.key_name(profile))
        return Response({"deleted": profile_id})

    form = AiProfileIn(profile, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    old_key_name = provider_service.key_name(profile)
    try:
        with transaction.atomic():
            if data.get("is_default"):
                AiProfile.objects.exclude(id=profile.id).filter(is_default=True).update(is_default=False)
            for k, v in data.items():
                setattr(profile, k, v)
            profile.save()
    except IntegrityError:
        return Response({"detail": "An AI profile with that name already exists."}, status=409)
    _audit_settings(request, "profile_changed", profile, data)
    if provider_service.key_name(profile) != old_key_name:
        _remove_unused_key(old_key_name)
    return Response(_profile_payload(profile))


def _remove_unused_key(name: str) -> None:
    """Do not leave a saved key behind that no provider uses any more. The profile change stands either way."""
    slot = key_store.provider_slot(name)
    if any(provider_service.key_name(p) == name for p in AiProfile.objects.all()):
        return
    if key_store.state(slot, name)["saved"]:
        try:
            key_store.remove(slot)
        except key_store.KeyStoreError:
            pass  # Logged by the key store.


def change_saved_key(request: Request, slot: str) -> Response | None:
    """PUT saves the key in ``{"key": …}``, DELETE removes it. The answer to a refusal, or None when it is done."""
    if not key_store.available():
        return Response({"detail": key_store.why_not()}, status=409)
    if not slot:
        return Response({"detail": "Give the key a name in this provider's settings first."}, status=400)
    try:
        if request.method == "DELETE":
            key_store.remove(slot)
        else:
            value = request.data.get("key") if isinstance(request.data, dict) else None
            key_store.save(slot, value if isinstance(value, str) else "")
    except key_store.KeyStoreError as exc:
        return Response({"detail": str(exc)}, status=400)
    return None


@api_view(["PUT", "DELETE"])
def profile_key(request: Request, profile_id: int) -> Response:
    """Save, replace or remove a provider's key in this computer's keychain. The key is never returned."""
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied
    profile = get_object_or_404(AiProfile, id=profile_id)
    refused = change_saved_key(request, key_store.provider_slot(provider_service.key_name(profile)))
    if refused is not None:
        return refused
    _audit_settings(request, "key_removed" if request.method == "DELETE" else "key_saved", profile, {})
    return Response(_profile_payload(profile))


def _audit_settings(request: Request, change: str, profile: AiProfile, data: dict) -> None:
    # Which settings changed, never their values: a profile holds keys and addresses.
    audit.record(request.user, actions.SETTINGS_AI, target=("ai profile", profile.id, profile.name),
                 detail={"change": change, "fields": sorted(data), "destination": profile.destination,
                         "provider": profile.kind})


@api_view(["POST"])
def profile_probe(request: Request, profile_id: int) -> Response:
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied
    profile = get_object_or_404(AiProfile, id=profile_id)
    return Response(provider_service.probe_profile(profile))


# ------------------------------------------------------------------ questions


@api_view(["GET", "POST"])
def questions(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        qs = AiQuestion.objects.filter(proceeding=proceeding).select_related("profile")[:50]
        citations = ai_scope.ui_citations(request.user, proceeding, qs)
        return Response(shown_words.cited(proceeding, [
            _question_payload(q, user=request.user, proceeding=proceeding, citations=citations[q.pk]) for q in qs]))

    form = QuestionIn(data=request.data)
    form.is_valid(raise_exception=True)
    profile = None
    if form.validated_data.get("profile_id"):
        profile = get_object_or_404(AiProfile, id=form.validated_data["profile_id"])
    expected = form.validated_data.get("destination")
    if expected and (not profile or profile.destination != expected):
        return Response({"detail": "The AI service changed. Select a service again."}, status=409)
    q = provider_service.enqueue_question(
        request.user,
        proceeding,
        form.validated_data["question"],
        profile=profile,
        model_id=form.validated_data.get("model_id", ""),
        reasoning_effort=form.validated_data.get("reasoning_effort", ""),
        fast_mode=bool(form.validated_data.get("fast_mode", False)),
        scope_labels=form.validated_data.get("labels") or [],
    )
    http_status = 202 if q.status == AiQuestion.Status.QUEUED else 201
    return Response(shown_words.cited(proceeding, [_question_payload(q, user=request.user, proceeding=proceeding)])[0], status=http_status)


@api_view(["GET"])
def question_detail(request: Request, code: str, question_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    q = get_object_or_404(AiQuestion.objects.select_related("profile"), id=question_id, proceeding=proceeding)
    return Response(shown_words.cited(proceeding, [_question_payload(q, user=request.user, proceeding=proceeding)])[0])


@api_view(["POST"])
def question_cancel(request: Request, code: str, question_id: int) -> Response:
    """Stop a question that is still waiting for the background worker (AI activity → Stop).

    A question the worker has already claimed cannot be interrupted; the worker only claims queued questions,
    so a stopped one is never run.
    """
    proceeding = get_object_or_404(Proceeding, code=code)
    q = get_object_or_404(AiQuestion, id=question_id, proceeding=proceeding)
    stopped = AiQuestion.objects.filter(id=q.id, status=AiQuestion.Status.QUEUED).update(
        status=AiQuestion.Status.CANCELLED,
        error_detail="Stopped before it started.",
        finished_at=timezone.now(),
    )
    if not stopped:
        return Response({"detail": "Only a question still waiting to start can be stopped."}, status=409)
    q.refresh_from_db()
    return Response(shown_words.cited(proceeding, [_question_payload(q, user=request.user, proceeding=proceeding)])[0])


# ------------------------------------------------------------------ snippets


@api_view(["GET", "POST"])
def snippets(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        status_filter = request.query_params.get("status") or None
        claim_filter = request.query_params.get("claim") or None
        return Response(
            snippet_service.list_snippets(
                request.user,
                proceeding,
                status=status_filter,
                destination=policy.UI,
                claim_local_id=claim_filter,
            )
        )

    form = ProposeSnippetIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        snippet, created = snippet_service.propose_snippet(
            request.user,
            proceeding,
            anchor_ids=data["anchor_ids"],
            kind=data["kind"],
            explanation=data["explanation"],
            topic_tags=data["topic_tags"],
            claim_local_id=data.get("claim_local_id") or None,
            idempotency_key=data["idempotency_key"],
            run_id=data["run_id"],
            provider_name=data["provider_name"],
            model_id=data["model_id"],
            destination=policy.UI,
        )
    except snippet_service.SnippetError as exc:
        return Response({"detail": str(exc)}, status=exc.status)

    # Reload prefetched relations for serialization
    snippet = (
        snippet_service.Snippet.objects.filter(id=snippet.id)
        .select_related("proceeding", "claim", "created_by", "reviewed_by")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item", "reviews__reviewer")
        .get()
    )
    payload = snippet_service.serialize_snippet(snippet, include_reviews=True)
    payload["created"] = created
    return Response(payload, status=201 if created else 200)


@api_view(["POST"])
def review_snippet(request: Request, code: str, snippet_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = ReviewSnippetIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        snippet = snippet_service.review_snippet(
            request.user,
            proceeding,
            snippet_id,
            status=data.get("status"),
            explanation=data.get("explanation"),
            topic_tags=data.get("topic_tags"),
            note=data.get("note", ""),
            expected_revision=data.get("expected_revision"),
        )
    except snippet_service.SnippetError as exc:
        return Response({"detail": str(exc)}, status=exc.status)

    snippet = (
        snippet_service.Snippet.objects.filter(id=snippet.id)
        .select_related("proceeding", "claim", "created_by", "reviewed_by")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item", "reviews__reviewer")
        .get()
    )
    return Response(snippet_service.serialize_snippet(snippet, include_reviews=True))


# ------------------------------------------------------------------ embeddings


@api_view(["POST"])
def reindex_embeddings(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = ReindexIn(data=request.data)
    form.is_valid(raise_exception=True)
    profile = None
    profile_id = form.validated_data.get("profile_id")
    if profile_id is not None:
        profile = get_object_or_404(AiProfile, id=profile_id)
    try:
        summary = embedding_service.reindex_proceeding_embeddings(
            request.user, proceeding, profile=profile, destination=policy.LOCAL_AI
        )
    except embedding_service.InvalidEmbeddingProfile as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(summary)


# ------------------------------------------------------------------ MCP tokens


@api_view(["GET", "POST"])
def mcp_tokens(request: Request) -> Response:
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied
    if request.method == "GET":
        qs = McpToken.objects.select_related("proceeding", "created_by").all()
        return Response([_token_payload(t) for t in qs])

    form = McpTokenIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    proceeding = None
    if data.get("proceeding_code"):
        proceeding = get_object_or_404(Proceeding, code=data["proceeding_code"])

    token, raw = McpToken.mint(
        name=data["name"],
        created_by=request.user,
        destination=data["destination"],
        proceeding=proceeding,
        expires_at=data.get("expires_at"),
    )
    audit.record(request.user, actions.SETTINGS_AI, target=("access token", token.id, token.name),
                 proceeding=proceeding, detail={"change": "token_created", "destination": token.destination})
    payload = _token_payload(token)
    payload["token"] = raw  # Shown once on creation
    return Response(payload, status=201)


@api_view(["POST"])
def revoke_mcp_token(request: Request, token_id: int) -> Response:
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied
    token = get_object_or_404(McpToken.objects.select_related("proceeding", "created_by"), id=token_id)
    if token.revoked_at is None:
        token.revoked_at = timezone.now()
        token.save(update_fields=["revoked_at"])
        audit.record(request.user, actions.SETTINGS_AI, target=("access token", token.id, token.name),
                     proceeding=token.proceeding, detail={"change": "token_revoked"})
    return Response(_token_payload(token))


@api_view(["GET", "PATCH"])
def embedded_models(request: Request) -> Response:
    from .services import local_settings

    if not local_settings.desktop():
        return Response({"desktop": False})
    denied = _require_ai_settings_permission(request)
    if denied is not None:
        return denied
    if request.method == "PATCH":
        data = request.data
        if (not isinstance(data, dict) or not isinstance(data.get("key"), str)
                or not isinstance(data.get("enabled"), bool)):
            return Response({"detail": "Choose a model and a switch setting."}, status=400)
        try:
            local_settings.update(data["key"], data["enabled"])
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        except OSError:
            return Response({"detail": "Could not save this computer’s settings."}, status=503)
    return Response({"desktop": True, **local_settings.options()})
