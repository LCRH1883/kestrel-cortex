"""A machine reading belongs to one preserved recording and one set of speech settings."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Transcription(models.Model):
    """One immutable identity per model revision and chosen language, including automatic detection."""

    acquisition = models.ForeignKey("osint.Acquisition", on_delete=models.PROTECT)
    model_name = models.CharField(max_length=20)
    revision = models.CharField(max_length=64)
    language = models.CharField(max_length=8, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("acquisition", "model_name", "revision", "language"),
                                    name="osint_transcription_settings"),
        ]


class TranscriptLine(models.Model):
    """Times are milliseconds in the original player timeline, including any leading silence."""

    transcription = models.ForeignKey(Transcription, on_delete=models.PROTECT, related_name="lines")
    number = models.PositiveIntegerField()
    start = models.PositiveIntegerField()
    end = models.PositiveIntegerField()
    text = models.TextField()
    language = models.CharField(max_length=8, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("transcription", "number"), name="osint_transcript_number"),
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")), name="osint_transcript_time"),
        ]


class TranscriptionJob(models.Model):
    class State(models.TextChoices):
        RUNNING = "running", "Running"
        STOPPED = "stopped", "Stopped"
        DONE = "done", "Finished"
        FAILED = "failed", "Failed"

    transcription = models.OneToOneField(Transcription, primary_key=True, on_delete=models.CASCADE, related_name="job")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=8, choices=State, default=State.RUNNING)
    run = models.UUIDField()
    # The queue may redeliver a timed-out job after it has already settled one or more parts.
    queued_ms = models.PositiveIntegerField(default=0, db_default=0)
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    done_ms = models.PositiveIntegerField(default=0)
    total_ms = models.PositiveIntegerField(null=True)
    line_count = models.PositiveIntegerField(default=0)
    detected = models.CharField(max_length=8, blank=True)
    error = models.CharField(max_length=240, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


def stop_jobs(**sources):
    """Call under the investigation lock. Restoring access must not restart a stopped job."""
    TranscriptionJob.objects.filter(state=TranscriptionJob.State.RUNNING, **sources).update(
        state=TranscriptionJob.State.STOPPED, updated_at=timezone.now())
