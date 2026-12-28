"""Reviewed groups of evidence items that share one origin. The app's own matches are in ``origin_models``."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding

from .base_models import Revisioned


class SourceOriginGroup(Revisioned):
    """Evidence items this proceeding has reviewed as sharing one origin (a copy, a forward, a quoted chain).

    A review aid for counting independent sources. Grouping never merges, hides or deduplicates
    anything: every item, occurrence, acquisition, grant and case-specific use stays as it is. "Proposed" groups
    are not counted as one origin; "independent" records a review that the items do NOT share an origin.
    Identical bytes (one Blob) are one origin without any group.
    """

    class ReviewStatus(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        REVIEWED = "reviewed", "Reviewed: one origin"
        INDEPENDENT = "independent", "Reviewed: independent"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="source_origin_groups")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. SO1")
    label = models.CharField(max_length=300)
    basis = models.TextField(blank=True, help_text="Why these items share (or do not share) an origin")
    review_status = models.CharField(max_length=12, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_source_origin_local_id")
        ]


class SourceOriginMember(models.Model):
    group = models.ForeignKey(SourceOriginGroup, on_delete=models.CASCADE, related_name="members")
    evidence_item = models.ForeignKey(
        "documents.EvidenceItem", on_delete=models.PROTECT, related_name="origin_memberships"
    )
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["group", "id"]
        constraints = [
            models.UniqueConstraint(fields=["group", "evidence_item"], name="uniq_source_origin_member")
        ]
