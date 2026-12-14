"""AI research memo runs (step 10).

A run is a machine-local log, like ``analysis.SuggestionRun``: it points at the draft it produced, and nothing that
syncs ever points back at it (no foreign key into it, no run id stored on a synced model).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding


class ResearchMemoRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    ACTIVE = (Status.QUEUED, Status.RUNNING)

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="+")
    profile = models.ForeignKey("ai.AiProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    destination = models.CharField(max_length=15, blank=True, help_text="The profile's destination when requested")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    options = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error = models.TextField(blank=True)
    problems = models.JSONField(default=list, blank=True)
    source_counts = models.JSONField(default=dict, blank=True)
    document = models.ForeignKey(
        "drafts.WorkingDocument", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    run_id = models.CharField(max_length=40, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["claim"], condition=Q(status__in=["queued", "running"]), name="uniq_active_memo_run_per_claim"
            ),
        ]

    def __str__(self) -> str:
        return f"Research memo {self.run_id} ({self.status})"
