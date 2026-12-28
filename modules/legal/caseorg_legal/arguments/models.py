"""How a passage of evidence bears on a claim, within one proceeding.

A use targets a claim, a factual proposition (analysis app), or both.

Invariants (checked in services.create_use, re-checked on every read):
- claim.proceeding == proceeding and proposition.proceeding == proceeding;
- the acquisition is permitted in that proceeding (APPROVED grant) and is a
  copy of the anchor's version (same item, same bytes);
- revoking the grant hides the use immediately (see services.visible_uses).
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, EvidenceItem


class EvidenceUse(models.Model):
    class Direction(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CONTRADICTS = "contradicts", "Contradicts"
        CONTEXT = "context", "Context"

    class ReviewStatus(models.TextChoices):
        DRAFT = "draft", "Draft"
        REVIEWED = "reviewed", "Reviewed"
        CONFLICT = "conflict", "Superseded offline review"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="evidence_uses")
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.PROTECT, related_name="evidence_uses"
    )
    proposition = models.ForeignKey(
        "analysis.FactualProposition", null=True, blank=True, on_delete=models.PROTECT, related_name="evidence_uses"
    )
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="uses")
    acquisition = models.ForeignKey(
        Acquisition, on_delete=models.PROTECT, related_name="uses",
        help_text="The permitted copy this use relies on",
    )
    anchor = models.ForeignKey(Anchor, on_delete=models.PROTECT, related_name="evidence_uses")
    direction = models.CharField(max_length=12, choices=Direction.choices)
    explanation = models.TextField(blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["claim", "created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["claim", "anchor"], name="uniq_use_claim_anchor"),
            models.UniqueConstraint(
                fields=["proposition", "anchor"], condition=models.Q(proposition__isnull=False),
                name="uniq_use_proposition_anchor",
            ),
            models.CheckConstraint(
                condition=models.Q(claim__isnull=False) | models.Q(proposition__isnull=False),
                name="use_has_target",
            ),
        ]

    @property
    def target_label(self) -> str:
        return self.claim.local_id if self.claim_id else self.proposition.local_id

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.target_label} {self.direction} anchor {self.anchor_id}"


class Argument(models.Model):
    """A proposition one side advances on a claim, with its reasoning.

    Invariants (services): claim.proceeding == proceeding; party (if any) is a
    party of that proceeding; linked evidence uses belong to the same proceeding.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        FINAL = "final", "Final"

    class Side(models.TextChoices):
        OURS = "ours", "Our side"
        OPPOSING = "opposing", "Opposing"
        NEUTRAL = "neutral", "Neutral"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="arguments")
    claim = models.ForeignKey(ClaimIssue, on_delete=models.PROTECT, related_name="arguments")
    side = models.CharField(max_length=10, choices=Side.choices)
    party = models.ForeignKey(
        "cases.ProceedingParty", null=True, blank=True, on_delete=models.PROTECT, related_name="arguments",
        help_text="Party advancing the argument in this proceeding",
    )
    title = models.CharField(max_length=300)
    text = models.TextField(blank=True, help_text="Reasoning, in the author's words")
    open_questions = models.TextField(blank=True, help_text="Unresolved questions and gaps")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    order = models.PositiveIntegerField(default=0)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["claim", "side", "order", "id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.claim.local_id} [{self.side}] {self.title}"


class ArgumentEvidence(models.Model):
    """An evidence use (same proceeding) relied on, answered or noted by an argument."""

    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CONTRADICTS = "contradicts", "Contradicts"
        CONTEXT = "context", "Context"

    argument = models.ForeignKey(Argument, on_delete=models.CASCADE, related_name="evidence_links")
    evidence_use = models.ForeignKey(EvidenceUse, on_delete=models.CASCADE, related_name="argument_links")
    role = models.CharField(max_length=12, choices=Role.choices)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["argument", "id"]
        constraints = [
            models.UniqueConstraint(fields=["argument", "evidence_use"], name="uniq_argument_evidence_use"),
        ]


class RecordLink(models.Model):
    """Undirected case annotation. Endpoints are stable sync identities, never replica-local PKs."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="record_links")
    first_kind = models.CharField(max_length=24)
    first_uuid = models.UUIDField()
    second_kind = models.CharField(max_length=24)
    second_uuid = models.UUIDField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "first_kind", "first_uuid", "second_kind", "second_uuid"],
                                    name="record_link_unique"),
        ]
        indexes = [models.Index(fields=["proceeding", "second_kind", "second_uuid"], name="record_link_reverse")]
