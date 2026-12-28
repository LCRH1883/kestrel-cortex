"""Suggested records with their citations and review history, suggestion runs, and search terms."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor

from .base_models import Revisioned


class GraphSuggestion(Revisioned):
    """A candidate record proposed by an AI provider, a deterministic rule or an import.

    Stored independently of any model stream. It never becomes a record by itself: a user accepts it, and the
    normal service then creates the record with its usual defaults (so an accepted relation is still "proposed"
    until reviewed, and nothing is a court finding). Citations are resolved on the server; a citation that does not
    resolve, or that the requested destination may not see, leaves the suggestion unresolved, never verified.
    """

    class Kind(models.TextChoices):
        EVENT = "event", "Event"
        DATE_ASSERTION = "date_assertion", "Date assertion"
        EVENT_RELATION = "event_relation", "Event relationship"
        PROPOSITION = "proposition", "Factual proposition"
        CLAIM_EVENT = "claim_event", "Allegation event"
        INCIDENT_LINK = "incident_link", "Incident membership"
        INFERENCE = "inference", "Reasoning step"
        COMMON_ORIGIN = "common_origin", "Common origin"
        INCONSISTENCY = "inconsistency", "Possible inconsistency"
        KEY_EVENT = "key_event", "Key-event candidate"
        SEARCH_TERM = "search_term", "Search term"

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        NEEDS_SOURCES = "needs_sources", "More sources requested"
        UNRESOLVED = "unresolved", "Left unresolved"

    class Origin(models.TextChoices):
        AI = "ai", "AI provider"
        RULE = "rule", "Deterministic rule"
        IMPORT = "import", "Import"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="graph_suggestions")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. SG1")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    payload = models.JSONField(default=dict, help_text="Normalised candidate (server-validated; opaque ids resolved)")
    rationale = models.TextField(blank=True)
    unresolved_questions = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PROPOSED)
    citations_ok = models.BooleanField(default=False, help_text="Every citation resolved and permitted")
    problems = models.JSONField(default=list, blank=True, help_text="[{code, message}] from server validation")
    origin = models.CharField(max_length=8, choices=Origin.choices, default=Origin.AI)
    rule = models.CharField(max_length=60, blank=True, help_text="Deterministic rule name, for origin=rule")
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    run_id = models.CharField(max_length=160, blank=True)
    destination = models.CharField(max_length=15, blank=True, help_text="Policy destination the proposer worked under")
    idempotency_key = models.CharField(max_length=160, blank=True)
    edited = models.BooleanField(default=False, help_text="Changed by the user before acceptance")
    reject_reason = models.TextField(
        blank=True, help_text="Why the user rejected it (optional); fed back into the next AI suggestion request",
    )
    accepted_kind = models.CharField(max_length=20, blank=True)
    accepted_id = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_graph_suggestion_local_id"),
            models.UniqueConstraint(
                fields=["proceeding", "idempotency_key"], condition=~Q(idempotency_key=""),
                name="uniq_graph_suggestion_idempotency",
            ),
        ]
        indexes = [models.Index(fields=["proceeding", "status"])]


class SuggestionCitation(models.Model):
    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        DESCRIBES = "describes", "Describes"
        CONTEXT = "context", "Context"

    suggestion = models.ForeignKey(GraphSuggestion, on_delete=models.CASCADE, related_name="citations")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="suggestion_citations",
        help_text="Null when the cited reference did not resolve",
    )
    reference = models.CharField(max_length=120, help_text="The reference as proposed, e.g. anchor:52")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.SUPPORTS)
    quote = models.TextField(blank=True, help_text="Server-resolved passage text (never the proposer's wording)")
    resolved = models.BooleanField(default=False)
    problem = models.CharField(max_length=300, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["suggestion", "order", "id"]


class SuggestionReview(models.Model):
    """Append-only review history of a suggestion."""

    suggestion = models.ForeignKey(GraphSuggestion, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_status = models.CharField(max_length=14)
    to_status = models.CharField(max_length=14)
    note = models.TextField(blank=True)
    changes = models.JSONField(default=dict, blank=True, help_text="Fields the reviewer edited: {field: [old, new]}")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["suggestion", "created_at", "id"]


class SearchTerm(models.Model):
    """A reviewed alias, synonym or tag that makes a record easier to find in ordinary search.

    Primary data, kept apart from the record's own text and from any source quote; searchable with AI turned off.
    A term is returned only while its target is visible to the proceeding.
    """

    class Kind(models.TextChoices):
        ALIAS = "alias", "Alias"
        SYNONYM = "synonym", "Synonym"
        TAG = "tag", "Topic tag"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="search_terms")
    term = models.CharField(max_length=200)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.ALIAS)
    target_kind = models.CharField(max_length=12, help_text="event|prop|incident|claim|element|item|inference")
    target_id = models.PositiveIntegerField()
    note = models.CharField(max_length=300, blank=True)
    suggestion = models.ForeignKey(
        GraphSuggestion, null=True, blank=True, on_delete=models.SET_NULL, related_name="search_terms"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "term", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "term", "target_kind", "target_id"], name="uniq_search_term_target"
            )
        ]


class SuggestionRun(models.Model):
    """One request for AI suggestions, run in the worker. Its suggestions are stored as they arrive, so an
    interrupted run keeps what it already proposed."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="suggestion_runs")
    run_id = models.CharField(max_length=160, unique=True)
    profile = models.ForeignKey("ai.AiProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    destination = models.CharField(max_length=15, blank=True)
    scope = models.JSONField(default=dict, help_text='{"kind": "claim"|"incident"|"event", "id": ...}')
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    error = models.TextField(blank=True)
    created_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
