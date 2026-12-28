"""Local opt-in and durable work for deterministic evidence matching."""

from django.conf import settings
from django.db import models


class LinkAutomation(models.Model):
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="link_automation")
    enabled = models.BooleanField(default=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    generation = models.PositiveIntegerField(default=0)
    recovery_since = models.DateTimeField(null=True, blank=True)
    recovery_cursor = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("proceeding", "actor"), name="link_automation_actor_case"),
        ]


class LinkWorkItem(models.Model):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETE = "complete", "Complete"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    automation = models.ForeignKey(LinkAutomation, on_delete=models.CASCADE, related_name="work_items")
    reading = models.ForeignKey("extraction.ExtractionRun", null=True, blank=True, on_delete=models.CASCADE)
    target = models.ForeignKey("analysis.ElementProposition", null=True, blank=True, on_delete=models.CASCADE)
    generation = models.PositiveIntegerField()
    request_key = models.CharField(max_length=64)
    target_digest = models.CharField(max_length=64, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    reason = models.CharField(max_length=32, blank=True)
    cursor = models.PositiveBigIntegerField(default=0)
    block_cursor = models.PositiveIntegerField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(reading__isnull=False, target__isnull=True)
                           | models.Q(reading__isnull=True, target__isnull=False)),
                name="link_work_one_selector",
            ),
            models.UniqueConstraint(fields=("automation", "generation", "request_key"), name="link_work_request"),
        ]
        indexes = [models.Index(fields=("state", "lease_until"), name="link_work_lease")]
