"""The source and recommendation behind each evidence-link proposal."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .proposition_models import FactualProposition


class LinkBasis(models.Model):
    """The original source and recommendation behind an evidence-use proposal."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT)
    proposal = models.OneToOneField(
        "ai.Proposal", on_delete=models.PROTECT, related_name="evidence_link_basis",
    )
    anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT)
    acquisition = models.ForeignKey("documents.Acquisition", on_delete=models.PROTECT)
    proposition = models.ForeignKey(FactualProposition, on_delete=models.PROTECT)
    claim = models.ForeignKey(ClaimIssue, null=True, blank=True, on_delete=models.PROTECT)
    direction = models.CharField(max_length=12)
    match_key = models.CharField(max_length=64)
    input_digest = models.CharField(max_length=64)
    target_digest = models.CharField(max_length=64)
    rule = models.CharField(max_length=80)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "match_key", "input_digest"], name="uniq_evidence_link_basis",
            ),
            models.CheckConstraint(
                condition=Q(direction__in=["supports", "contradicts", "context"]), name="link_basis_direction",
            ),
        ]
