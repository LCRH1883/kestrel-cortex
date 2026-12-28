from django.conf import settings
from django.db import models


class Checklist(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=80)
    question = models.TextField(blank=True)
    scope = models.TextField(blank=True)
    tasks = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="osint_checklist_owner_name")]


class LineReview(models.Model):
    line = models.OneToOneField("osint.TranscriptLine", on_delete=models.CASCADE, related_name="review")
    speaker = models.CharField(max_length=100, blank=True)
    correction = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)


class PageWatch(models.Model):
    source = models.OneToOneField("osint.Acquisition", on_delete=models.CASCADE, related_name="+")
    latest = models.ForeignKey("osint.Acquisition", on_delete=models.CASCADE, related_name="+")
    active = models.BooleanField(default=True)
    interval = models.PositiveSmallIntegerField(default=24)
    due = models.DateTimeField(db_index=True)
    checked = models.DateTimeField(null=True)
    changed = models.BooleanField(default=False)
    error = models.CharField(max_length=200, blank=True)


class AuditEntry(models.Model):
    """Local action receipts. Numeric references survive erasure without retaining evidence text."""
    owner_id = models.PositiveBigIntegerField()
    investigation_id = models.PositiveBigIntegerField()
    recorded_at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=120)
    references = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["owner_id", "investigation_id", "-id"], name="osint_action_history")]
