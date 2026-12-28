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
        GEMINI = "gemini", "Google Gemini"

    class Destination(models.TextChoices):
        LOCAL_AI = "local_ai", "Local AI (on-machine)"
        HOSTED_AI = "hosted_ai", "Hosted AI (external)"

    LOCAL_ONLY_KINDS = frozenset({Kind.LOCAL_OLLAMA, Kind.HERMES_LOCAL})
    HOSTED_ONLY_KINDS = frozenset({Kind.OPENAI, Kind.ANTHROPIC, Kind.GEMINI})

    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    destination = models.CharField(max_length=15, choices=Destination.choices, default=Destination.LOCAL_AI)
    base_url = models.CharField(max_length=500, blank=True)
    model_id = models.CharField(max_length=200)
    reasoning_effort = models.CharField(max_length=16, blank=True, default="")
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
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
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
    model_id = models.CharField(max_length=200, blank=True, default="")
    reasoning_effort = models.CharField(max_length=16, blank=True, default="")
    fast_mode = models.BooleanField(default=False)
    question = models.TextField()
    answer = models.TextField(blank=True)
    citations = models.JSONField(default=list, blank=True)
    # A queued question must not follow a changed profile to a different destination.
    requested_destination = models.CharField(max_length=15, null=True, blank=True)
    # Evidence labels the question is about (the selection in the ✦ AI view); empty = the whole case. Retrieval
    # only narrows to these: the scope and policy checks still decide what may be read.
    scope_labels = models.JSONField(default=list, blank=True)
    # Places whose text gives orders to an AI and was kept from it (services/left_out.py): label, version and page.
    left_out = models.JSONField(default=list, db_default=[], blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OK)
    error_detail = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class AgentPrivilegeOverride(models.Model):
    """Historical audit record. It no longer authorizes access to evidence.
    Append-only in Django (save/delete guards) and PostgreSQL (BEFORE UPDATE OR DELETE trigger).
    """

    proceeding = models.ForeignKey(
        Proceeding, on_delete=models.PROTECT, related_name="agent_privilege_overrides"
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    agent_id = models.CharField(max_length=32)
    provider_name = models.CharField(max_length=120, blank=True)
    reason = models.TextField()
    evidence_item_ids = models.JSONField(default=list, blank=True)
    document_version_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("AgentPrivilegeOverride rows are append-only; they cannot be changed or deleted")
        if not (self.reason or "").strip():
            raise ValueError("AgentPrivilegeOverride requires a non-empty reason")
        super().save(*args, **kwargs)

    def delete(self, *args, allow_synthetic_purge: bool = False, **kwargs):
        if not allow_synthetic_purge:
            raise ValueError("AgentPrivilegeOverride rows are append-only; they cannot be changed or deleted")
        return super().delete(*args, **kwargs)

    def __str__(self) -> str:
        return f"AgentPrivilegeOverride {self.id} ({self.proceeding.code}, {self.agent_id})"


class McpToken(models.Model):
    """Scoped, revocable credential for the local stdio and HTTP MCP server.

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
    privilege_override = models.ForeignKey(
        AgentPrivilegeOverride,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mcp_tokens",
    )
    token_sha256 = models.CharField(max_length=64, unique=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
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
        privilege_override: AgentPrivilegeOverride | None = None,
    ) -> tuple["McpToken", str]:
        raw = f"co_mcp_{secrets.token_urlsafe(32)}"
        token = cls.objects.create(
            name=name,
            proceeding=proceeding,
            destination=destination,
            privilege_override=privilege_override,
            token_sha256=cls.hash_token(raw),
            expires_at=expires_at,
            created_by=created_by,
        )
        return token, raw


class AgentRun(models.Model):
    """Managed, sandboxed CLI agent run executed asynchronously in the worker."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        REFUSED = "refused", "Refused"

    class AuthMethod(models.TextChoices):
        API_KEY = "api_key", "API key"
        SUBSCRIPTION = "subscription", "Subscription"

    run_id = models.CharField(max_length=64, unique=True)
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="agent_runs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    agent_id = models.CharField(max_length=24)
    model_id = models.CharField(max_length=200, blank=True)
    reasoning_effort = models.CharField(max_length=16, blank=True, default="")
    fast_mode = models.BooleanField(default=False)
    auth_method = models.CharField(max_length=24, choices=AuthMethod.choices, default=AuthMethod.API_KEY)
    prompt = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    allow_file_tools = models.BooleanField(default=False)
    allow_web_search = models.BooleanField(default=False)
    persist_session = models.BooleanField(default=False)
    enforced_by = models.CharField(max_length=32, blank=True)
    mcp_token = models.ForeignKey(
        McpToken, null=True, blank=True, on_delete=models.SET_NULL, related_name="agent_runs"
    )
    privilege_override = models.ForeignKey(
        AgentPrivilegeOverride, null=True, blank=True, on_delete=models.PROTECT, related_name="agent_runs"
    )
    # The finished run this one follows up. Its context is rebuilt and checked against today's policy at launch.
    # CASCADE: without the earlier run's reads, what this one's context rests on could no longer be checked.
    continues = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="follow_ups"
    )
    # False for runs made before AgentRunRead existed: what they read is unknown, so they cannot be continued.
    reads_tracked = models.BooleanField(default=False, db_default=False)
    cli_session_id = models.CharField(max_length=200, blank=True)
    final_answer = models.TextField(blank=True)
    error_detail = models.TextField(blank=True)
    exit_code = models.IntegerField(null=True, blank=True)
    timeout_s = models.PositiveIntegerField(default=300)
    max_turns = models.PositiveIntegerField(default=15)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"AgentRun {self.run_id} ({self.agent_id}, {self.status})"


class AgentEvent(models.Model):
    """Ordered transcript event recorded during an AgentRun."""

    class Kind(models.TextChoices):
        STATUS = "status", "Status"
        MESSAGE = "message", "Message"
        TOOL_CALL = "tool_call", "Tool call"
        TOOL_RESULT = "tool_result", "Tool result"
        PROPOSAL = "proposal", "Proposal"
        ERROR = "error", "Error"

    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="events")
    seq = models.PositiveIntegerField()
    kind = models.CharField(max_length=20, choices=Kind.choices)
    summary = models.CharField(max_length=300, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["seq", "id"]
        constraints = [
            models.UniqueConstraint(fields=["run", "seq"], name="uniq_agent_event_seq"),
        ]

    def __str__(self) -> str:
        return f"AgentEvent {self.run_id}#{self.seq} ({self.kind})"


class AgentRunRead(models.Model):
    """Which sources one case-tool answer gave an agent run (ids only, never text).

    Written by the app when it answers the tool call, not taken from the agent's own output.
    """

    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="reads")
    tool = models.CharField(max_length=80)
    version_ids = models.JSONField(default=list)
    block_ids = models.JSONField(default=list)
    anchor_ids = models.JSONField(default=list)
    snippet_ids = models.JSONField(default=list)
    # Tools whose answers combine many records: version_ids is everything they could draw on, and this holds a digest
    # of the withheld messages of each chat among them.
    broad = models.BooleanField(default=False)
    chat_states = models.JSONField(default=dict)
    # False when a source in the answer could not be identified.
    complete = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Proposal(models.Model):
    """Structured case-record proposal created by an AI agent for explicit human review.

    AI agents never write directly to case records, court filings, binders, or the vault.
    A Proposal stays ``pending`` until an authenticated human explicitly accepts (calling
    normal application services) or rejects it.
    """

    class Kind(models.TextChoices):
        CLAIM = "claim", "Claim / issue"
        POSITION = "position", "Party position"
        ARGUMENT = "argument", "Argument"
        EVIDENCE_USE = "evidence_use", "Evidence use"
        COMMENT = "comment", "Source comment"
        TAG = "tag", "Evidence tag"
        DRAFT = "draft", "Working draft"
        SNIPPET = "snippet", "AI snippet"
        DEADLINE = "deadline", "Deadline or court date"
        PROOF_CONCERN = "proof_concern", "Weak proof to look at"
        DRAFT_EDITS = "draft_edits", "Suggested edits to a draft"
        TASK = "task", "Task"
        EVENT = "event", "Chronology event"
        BINDER_ORDER = "binder_order", "New order for a binder"
        TRANSLATION = "translation", "Translation of a document"
        LIST_ORDER = "list_order", "Order for a list"
        REQUIREMENT = "requirement", "Something a document requires"
        PERSON_NOTE = "person_note", "Why a person matters"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="ai_proposals")
    run = models.ForeignKey(AgentRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="proposals")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    title = models.CharField(max_length=300)
    rationale = models.TextField(blank=True)
    payload = models.JSONField(default=dict)
    citations = models.JSONField(default=list, blank=True)
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    review_notes = models.TextField(blank=True)
    created_object_type = models.CharField(max_length=80, blank=True)
    created_object_id = models.CharField(max_length=80, blank=True)
    # What accepting made, as its handler described it (e.g. a claim's local id, an item's label), so the Inbox can
    # link to it. Empty for proposals accepted before this was kept.
    created_summary = models.JSONField(default=dict, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["proceeding", "status", "-created_at"], name="ai_proposal_proc_stat_crt_idx"),
        ]

    def __str__(self) -> str:
        return f"Proposal {self.id} ({self.proceeding.code}, {self.kind}, {self.status})"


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



class DocumentSummary(models.Model):
    """A short AI-written summary of one document version (CF7), shown in the reader's right panel.

    Always marked as AI-written. Never evidence and never a court record. A new version of the document needs a new
    summary; older ones are kept (append-only). Items marked not for court are summarised by a local model only.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="document_summaries")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="ai_summaries")
    text = models.TextField()
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    destination = models.CharField(max_length=15, blank=True)
    partial = models.BooleanField(default=False, help_text="Only part of the text fitted in the request")
    left_out = models.JSONField(default=list, db_default=[], blank=True, help_text="Places kept from the AI (services/left_out.py)")
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    made_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-made_at", "-id"]
        indexes = [models.Index(fields=["proceeding", "version", "-made_at"], name="ai_docsummary_ver_idx")]

    def __str__(self) -> str:
        return f"DocumentSummary {self.id} ({self.version_id})"


from .translation_models import DocumentTranslation  # noqa: E402,F401  (its text follows its document)
