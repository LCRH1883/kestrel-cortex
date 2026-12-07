"""AI provider profiles, durable snippets, passage embeddings, Q&A history and MCP tokens."""

from __future__ import annotations

import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import SourceBlock


class AiProfile(models.Model):
    """Configuration for a local or hosted AI provider.

    Secrets are never stored here: ``api_key_env`` names an environment variable
    read server-side when invoking a hosted SDK.
    """

    class Kind(models.TextChoices):
        LOCAL_OLLAMA = "local_ollama", "Local Ollama"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI-compatible"
        HERMES_LOCAL = "hermes_local", "Nous Hermes (local)"
        OPENAI = "openai", "OpenAI"
        ANTHROPIC = "anthropic", "Anthropic Claude"

    class Destination(models.TextChoices):
        LOCAL_AI = "local_ai", "Local AI (on-machine)"
        HOSTED_AI = "hosted_ai", "Hosted AI (external)"

    LOCAL_ONLY_KINDS = frozenset({Kind.LOCAL_OLLAMA, Kind.HERMES_LOCAL})
    HOSTED_ONLY_KINDS = frozenset({Kind.OPENAI, Kind.ANTHROPIC})

    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    destination = models.CharField(max_length=15, choices=Destination.choices, default=Destination.LOCAL_AI)
    base_url = models.CharField(max_length=500, blank=True)
    model_id = models.CharField(max_length=200)
    embedding_base_url = models.CharField(max_length=500, blank=True)
    embedding_model_id = models.CharField(max_length=200, blank=True)
    api_key_env = models.CharField(
        max_length=120, blank=True, help_text="Environment variable holding the API key; never store raw keys"
    )
    enabled = models.BooleanField(default=True)
    supports_tools = models.BooleanField(default=True)
    supports_embeddings = models.BooleanField(default=False)
    timeout_s = models.PositiveIntegerField(default=60)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "name", "id"]

    def enforce_destination(self) -> None:
        if self.kind in self.LOCAL_ONLY_KINDS:
            self.destination = self.Destination.LOCAL_AI
        elif self.kind in self.HOSTED_ONLY_KINDS:
            self.destination = self.Destination.HOSTED_AI
        elif not self.destination:
            self.destination = self.Destination.LOCAL_AI

    def save(self, *args, **kwargs):
        self.enforce_destination()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.kind} / {self.destination})"


class Snippet(models.Model):
    """Durable, reviewable excerpt backed by one or more authoritative source anchors.

    ``verbatim_text`` and ``quote_sha256`` are populated by the server from the
    referenced Anchor(s) in source order and are immutable after creation.
    ``explanation`` and ``topic_tags`` may be edited during review without ever
    altering the verbatim quote.
    """

    class Status(models.TextChoices):
        CANDIDATE = "candidate", "Candidate"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        STALE = "stale", "Stale"

    class Kind(models.TextChoices):
        QUOTE = "quote", "Quote"
        SUMMARY = "summary", "Summary"
        INFERENCE = "inference", "Inference"
        TRANSLATION = "translation", "Translation"
        TIMELINE_POINT = "timeline_point", "Timeline point"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="snippets")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.CANDIDATE)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.QUOTE)
    verbatim_text = models.TextField(help_text="Authoritative server-resolved quote; immutable after creation")
    quote_sha256 = models.CharField(max_length=64, blank=True)
    explanation = models.TextField(blank=True, help_text="Editable summary, inference, translation or label")
    topic_tags = models.JSONField(default=list, blank=True)
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="snippets"
    )
    source_version = models.ForeignKey(
        DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="snippets"
    )
    idempotency_key = models.CharField(max_length=160, blank=True)
    run_id = models.CharField(max_length=160, blank=True)
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "run_id", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="uniq_snippet_idempotency",
            ),
        ]

    def __str__(self) -> str:
        return f"Snippet {self.id} ({self.proceeding.code}, {self.status})"


class SnippetAnchor(models.Model):
    snippet = models.ForeignKey(Snippet, on_delete=models.CASCADE, related_name="snippet_anchors")
    anchor = models.ForeignKey(Anchor, on_delete=models.PROTECT, related_name="snippet_links")
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["snippet", "anchor"], name="uniq_snippet_anchor"),
        ]


class SnippetReview(models.Model):
    snippet = models.ForeignKey(Snippet, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    previous_status = models.CharField(max_length=15)
    new_status = models.CharField(max_length=15)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class PassageEmbedding(models.Model):
    """Dense vector for a SourceBlock or Snippet, stored as JSON list[float]."""

    block = models.OneToOneField(
        SourceBlock, null=True, blank=True, on_delete=models.CASCADE, related_name="embedding"
    )
    snippet = models.OneToOneField(
        Snippet, null=True, blank=True, on_delete=models.CASCADE, related_name="embedding"
    )
    model_id = models.CharField(max_length=200, default="local-hash-v1")
    dimensions = models.PositiveIntegerField(default=128)
    vector = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(block__isnull=False) | Q(snippet__isnull=False),
                name="embedding_has_target",
            ),
        ]


class AiQuestion(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "OK"
        PROVIDER_ERROR = "provider_error", "Provider error"
        AUTH_ERROR = "auth_error", "Authentication error"
        NO_RESULTS = "no_results", "No results"
        CANCELLED = "cancelled", "Cancelled"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="ai_questions")
    profile = models.ForeignKey(
        AiProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name="questions"
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    question = models.TextField()
    answer = models.TextField(blank=True)
    citations = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OK)
    error_detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class McpToken(models.Model):
    """Scoped, revocable credential for the local stdio MCP server.

    ``destination`` explicitly declares whether the consuming client may send
    returned excerpts to a hosted model (e.g. Claude Code / Codex -> hosted_ai)
    or keeps everything on-machine (e.g. local Hermes -> local_ai).
    """

    name = models.CharField(max_length=120)
    proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="mcp_tokens"
    )
    destination = models.CharField(
        max_length=15, choices=AiProfile.Destination.choices, default=AiProfile.Destination.LOCAL_AI
    )
    token_sha256 = models.CharField(max_length=64, unique=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @staticmethod
    def hash_token(raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @classmethod
    def mint(
        cls,
        *,
        name: str,
        created_by,
        destination: str = AiProfile.Destination.LOCAL_AI,
        proceeding: Proceeding | None = None,
        expires_at=None,
    ) -> tuple["McpToken", str]:
        raw = f"co_mcp_{secrets.token_urlsafe(32)}"
        token = cls.objects.create(
            name=name,
            proceeding=proceeding,
            destination=destination,
            token_sha256=cls.hash_token(raw),
            expires_at=expires_at,
            created_by=created_by,
        )
        return token, raw


class AgentRuntimeConfig(models.Model):
    """Machine-local runtime policy and storage cleanup settings for managed AI CLIs.

    Singleton row (pk=1). Built-in file/edit tools and web search are off by
    default; automatic scratch/cache pruning is on by default so CLI transcripts
    and package caches cannot grow unbounded or retain stale working copies.
    """

    allow_scratch_file_tools = models.BooleanField(
        default=False,
        help_text="Allow opt-in built-in Read/Edit/Write tools confined to a run's scratch folder",
    )
    allow_web_search = models.BooleanField(
        default=False,
        help_text="Allow opt-in built-in WebSearch tool for agent CLI runs",
    )
    persist_cli_sessions = models.BooleanField(
        default=False,
        help_text="Keep CLI session files on disk for resume instead of running ephemereally",
    )
    auto_cleanup_enabled = models.BooleanField(default=True)
    retention_days = models.PositiveSmallIntegerField(default=7)
    max_storage_mb = models.PositiveIntegerField(default=500)
    keep_previous_versions = models.PositiveSmallIntegerField(default=1)
    last_cleanup_at = models.DateTimeField(null=True, blank=True)
    last_cleanup_freed_bytes = models.BigIntegerField(default=0)
    last_cleanup_summary = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "AI agent runtime configuration"

    @classmethod
    def load(cls) -> "AgentRuntimeConfig":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

