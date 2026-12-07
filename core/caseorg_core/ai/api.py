"""REST API for AI provider profiles, scoped Q&A, durable snippets, embeddings, and MCP tokens."""

from __future__ import annotations

import os

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from .models import AiProfile, AiQuestion, McpToken
from .services import embeddings as embedding_service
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
    embedding_base_url = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    embedding_model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    api_key_env = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    enabled = serializers.BooleanField(required=False, default=True)
    supports_tools = serializers.BooleanField(required=False, default=True)
    supports_embeddings = serializers.BooleanField(required=False, default=False)
    timeout_s = serializers.IntegerField(min_value=1, max_value=600, required=False, default=60)
    is_default = serializers.BooleanField(required=False, default=False)

    def validate_api_key_env(self, value: str) -> str:
        val = value.strip()
        if val and not val.replace("_", "").isalnum():
            raise serializers.ValidationError("api_key_env must be an environment variable name, not a secret value.")
        return val


class QuestionIn(serializers.Serializer):
    question = serializers.CharField(max_length=4000)
    profile_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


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
    env_name = (p.api_key_env or "").strip()
    if not env_name:
        if p.kind == AiProfile.Kind.OPENAI:
            env_name = "OPENAI_API_KEY"
        elif p.kind == AiProfile.Kind.ANTHROPIC:
            env_name = "ANTHROPIC_API_KEY"
    return {
        "id": p.id,
        "name": p.name,
        "kind": p.kind,
        "destination": p.destination,
        "base_url": p.base_url,
        "model_id": p.model_id,
        "embedding_base_url": p.embedding_base_url,
        "embedding_model_id": p.embedding_model_id,
        "api_key_env": p.api_key_env,
        "has_api_key": bool(env_name and os.environ.get(env_name, "").strip()),
        "enabled": p.enabled,
        "supports_tools": p.supports_tools,
        "supports_embeddings": p.supports_embeddings,
        "timeout_s": p.timeout_s,
        "is_default": p.is_default,
        "created_at": p.created_at.isoformat(),
    }


def _question_payload(q: AiQuestion, *, user, proceeding: Proceeding) -> dict:
    # Re-filter citations at read time so revoked grants take effect immediately.
    citations = ai_scope.filter_citations(user, proceeding, q.citations or [], destination=policy.UI)
    return {
        "id": q.id,
        "proceeding": proceeding.code,
        "profile_id": q.profile_id,
        "profile_name": q.profile.name if q.profile_id else None,
        "destination": q.profile.destination if q.profile_id else None,
        "question": q.question,
        "answer": q.answer,
        "citations": citations,
        "status": q.status,
        "error_detail": q.error_detail,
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
        "created_by": t.created_by.username,
        "created_at": t.created_at.isoformat(),
    }


# ------------------------------------------------------------------ profiles


@api_view(["GET", "POST"])
def profiles(request: Request) -> Response:
    if request.method == "GET":
        return Response([_profile_payload(p) for p in AiProfile.objects.all()])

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
    return Response(_profile_payload(profile), status=201)


@api_view(["PATCH", "DELETE"])
def profile_detail(request: Request, profile_id: int) -> Response:
    profile = get_object_or_404(AiProfile, id=profile_id)
    if request.method == "DELETE":
        profile.delete()
        return Response({"deleted": profile_id})

    form = AiProfileIn(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    try:
        with transaction.atomic():
            if data.get("is_default"):
                AiProfile.objects.exclude(id=profile.id).filter(is_default=True).update(is_default=False)
            for k, v in data.items():
                setattr(profile, k, v)
            profile.save()
    except IntegrityError:
        return Response({"detail": "An AI profile with that name already exists."}, status=409)
    return Response(_profile_payload(profile))


@api_view(["POST"])
def profile_probe(request: Request, profile_id: int) -> Response:
    profile = get_object_or_404(AiProfile, id=profile_id)
    return Response(provider_service.probe_profile(profile))


# ------------------------------------------------------------------ questions


@api_view(["GET", "POST"])
def questions(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        qs = AiQuestion.objects.filter(proceeding=proceeding).select_related("profile")[:50]
        return Response([_question_payload(q, user=request.user, proceeding=proceeding) for q in qs])

    form = QuestionIn(data=request.data)
    form.is_valid(raise_exception=True)
    profile = None
    if form.validated_data.get("profile_id"):
        profile = get_object_or_404(AiProfile, id=form.validated_data["profile_id"])
    q = provider_service.ask_question(
        request.user,
        proceeding,
        form.validated_data["question"],
        profile=profile,
    )
    return Response(_question_payload(q, user=request.user, proceeding=proceeding), status=201)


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
    profile = None
    profile_id = request.data.get("profile_id") if isinstance(request.data, dict) else None
    if profile_id:
        profile = get_object_or_404(AiProfile, id=profile_id)
    summary = embedding_service.reindex_proceeding_embeddings(
        request.user, proceeding, profile=profile, destination=policy.LOCAL_AI
    )
    return Response(summary)


# ------------------------------------------------------------------ MCP tokens


@api_view(["GET", "POST"])
def mcp_tokens(request: Request) -> Response:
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
    payload = _token_payload(token)
    payload["token"] = raw  # Shown once on creation
    return Response(payload, status=201)


@api_view(["POST"])
def revoke_mcp_token(request: Request, token_id: int) -> Response:
    token = get_object_or_404(McpToken.objects.select_related("proceeding", "created_by"), id=token_id)
    if token.revoked_at is None:
        token.revoked_at = timezone.now()
        token.save(update_fields=["revoked_at"])
    return Response(_token_payload(token))
