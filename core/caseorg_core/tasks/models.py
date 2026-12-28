"""Proceeding-scoped tasks with backlinks to any record in Case Organizer."""

from django.conf import settings
from django.db import models
from django.db.models import Case, F, IntegerField, Value, When
from django.utils import timezone

from caseorg_core.cases.models import Proceeding


class TaskQuerySet(models.QuerySet):
    def ordered(self):
        """Active tasks first, then urgent/high priority, earliest due_date, newest created_at."""
        active_rank = Case(
            When(status__in=Task.OPEN_STATUSES, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
        priority_rank = Case(
            When(priority=Task.Priority.URGENT, then=Value(0)),
            When(priority=Task.Priority.HIGH, then=Value(1)),
            When(priority=Task.Priority.NORMAL, then=Value(2)),
            When(priority=Task.Priority.LOW, then=Value(3)),
            default=Value(4),
            output_field=IntegerField(),
        )
        return self.annotate(
            _active_rank=active_rank,
            _priority_rank=priority_rank,
        ).order_by("_active_rank", "_priority_rank", F("due_date").asc(nulls_last=True), "-created_at")


class Task(models.Model):
    class Status(models.TextChoices):
        TODO = "todo", "To do"
        IN_PROGRESS = "in_progress", "In progress"
        WAITING = "waiting", "Waiting"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"
        NOT_PURSUED = "not_pursued", "Not pursued"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    class GapType(models.TextChoices):
        """Analysis gaps: workflow prompts, never an adverse conclusion."""

        UNSUPPORTED_PREMISE = "unsupported_premise", "Required premise has no supporting source"
        CONTESTED_PREMISE = "contested_premise", "Premise is challenged"
        UNSUPPORTED_ELEMENT = "unsupported_element", "Element has no supporting proposition"
        MISSING_AUTHORITY = "missing_authority", "No authority recorded"
        UNVERIFIED_AUTHORITY = "unverified_authority", "Authority pinpoint not checked"
        UNKNOWN_DATE = "unknown_date", "Date unknown"
        UNPROCESSED_DOCUMENT = "unprocessed_document", "Document not processed"
        PROVENANCE = "provenance", "Possible common origin not reviewed"
        MISSING_BINDER = "missing_binder", "No binder placement"
        MISSING_DOCUMENT = "missing_document", "Document to obtain"
        OTHER = "other", "Other analysis gap"

    OPEN_STATUSES = (Status.TODO, Status.IN_PROGRESS, Status.WAITING)

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.TODO)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    due_date = models.DateField(null=True, blank=True)
    assignee = models.CharField(max_length=120, blank=True)

    source_kind = models.CharField(max_length=30, blank=True)
    source_label = models.CharField(max_length=200, blank=True)
    source_url = models.CharField(max_length=400, blank=True)

    claim_local_id = models.CharField(max_length=40, blank=True)
    evidence_label = models.CharField(max_length=40, blank=True)
    anchor_id = models.PositiveIntegerField(null=True, blank=True)
    draft_id = models.PositiveIntegerField(null=True, blank=True)
    comment_id = models.PositiveIntegerField(null=True, blank=True)
    correspondence_label = models.CharField(max_length=40, blank=True)
    review_anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT, null=True, related_name="+")
    comparison_anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT, null=True, related_name="+")

    # Analysis gap tasks (blank gap_type = an ordinary task). gap_key identifies the derived gap, e.g.
    # "prop:12:unsupported_premise", so one gap has at most one task; target_* name the record it is about.
    gap_type = models.CharField(max_length=24, choices=GapType.choices, blank=True)
    gap_key = models.CharField(max_length=120, blank=True)
    target_kind = models.CharField(max_length=12, blank=True)
    target_id = models.PositiveIntegerField(null=True, blank=True)
    rationale = models.TextField(blank=True, help_text="Why it is deferred or not pursued")

    completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TaskQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["proceeding", "status"]),
            models.Index(fields=["proceeding", "due_date"]),
            models.Index(fields=["proceeding", "gap_type"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "gap_key"], condition=~models.Q(gap_key=""), name="uniq_task_gap_key"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code} task #{self.id}: {self.title}"

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN_STATUSES

    @property
    def is_overdue(self) -> bool:
        return self.is_open and self.due_date is not None and self.due_date < timezone.localdate()
