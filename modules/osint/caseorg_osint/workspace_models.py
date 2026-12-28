"""Local draft versions and pending work. Never embed original bytes in task messages."""
from django.db import models
from django.utils import timezone


class DraftVersion(models.Model):
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    draft = models.UUIDField()
    revision = models.PositiveIntegerField()
    content = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("investigation", "draft", "revision"),
                                               name="osint_draft_revision")]


class ProcessingJob(models.Model):
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    acquisition = models.ForeignKey("osint.Acquisition", null=True, on_delete=models.CASCADE)
    request_id = models.UUIDField()
    action = models.CharField(max_length=16)
    state = models.CharField(max_length=16, default="queued")
    options = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("investigation", "request_id"), name="osint_processing_request")]


def stop_pending(**scope):
    """Call under the investigation lock. Restoring access requires explicit resumption."""
    ProcessingJob.objects.filter(state="queued", **scope).update(state="stopped", updated_at=timezone.now())


class PendingChunk(models.Model):
    job = models.ForeignKey(ProcessingJob, related_name="chunks", on_delete=models.CASCADE)
    data = models.BinaryField()
