"""Progress of local text recognition over every page of one original."""

from django.conf import settings
from django.db import models


class TextRecognition(models.Model):
    class State(models.TextChoices):
        RUNNING = "running", "Running"
        STOPPED = "stopped", "Stopped"
        DONE = "done", "Finished"
        FAILED = "failed", "Failed"

    acquisition = models.OneToOneField("osint.Acquisition", primary_key=True, on_delete=models.CASCADE,
                                       related_name="recognition")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    state = models.CharField(max_length=8, choices=State, default=State.RUNNING)
    # Only the newest run may continue. A queued job from an earlier one stops at its next page.
    run = models.UUIDField()
    page_count = models.PositiveIntegerField(null=True)
    next_page = models.PositiveIntegerField(default=1)
    with_text = models.PositiveIntegerField(default=0)
    blank = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
