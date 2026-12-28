"""Investigation work and its optional links to pinned evidence."""

from django.db import models


class WorkItem(models.Model):
    class Kind(models.TextChoices):
        TASK = "task", "Task"
        LEAD = "lead", "Lead"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        WAITING = "waiting", "Waiting"
        DONE = "done", "Done"
        DISMISSED = "dismissed", "Dismissed"

    class Priority(models.TextChoices):
        HIGH = "high", "High"
        NORMAL = "normal", "Normal"
        LOW = "low", "Low"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    research = models.ForeignKey("osint.ResearchEntry", on_delete=models.SET_NULL, null=True, related_name="work_items")
    research_revision = models.PositiveIntegerField(null=True)
    kind = models.CharField(max_length=8, choices=Kind)
    title = models.CharField(max_length=240)
    notes = models.TextField(max_length=4000, blank=True)
    next_step = models.TextField(max_length=1000, blank=True)
    priority = models.CharField(max_length=8, choices=Priority, default=Priority.NORMAL)
    status = models.CharField(max_length=12, choices=Status, default=Status.OPEN)
    due_on = models.DateField(null=True, blank=True)
    follow_up_on = models.DateField(null=True, blank=True)
    converted_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    revision = models.PositiveIntegerField(default=1)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["investigation", "request_id"], name="osint_work_request"),
        ]
        indexes = [
            models.Index(fields=["investigation", "status", "due_on"], name="osint_work_due"),
            models.Index(fields=["investigation", "follow_up_on"], name="osint_work_follow_up"),
        ]


class WorkItemCitation(models.Model):
    item = models.ForeignKey(WorkItem, on_delete=models.CASCADE, related_name="citations")
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["item", "anchor"], name="osint_work_citation"),
        ]
