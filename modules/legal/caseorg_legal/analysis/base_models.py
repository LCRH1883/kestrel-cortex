"""Shared parts of the analysis records: the review states and the revision counter."""

from django.db import models


class ReviewStatus(models.TextChoices):
    PROPOSED = "proposed", "Proposed"
    REVIEWED = "reviewed", "Reviewed"
    REJECTED = "rejected", "Rejected"


class Revisioned(models.Model):
    """Optimistic concurrency: every update must name the revision it was based on."""

    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
