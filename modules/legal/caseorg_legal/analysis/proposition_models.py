"""Legal elements, factual propositions, party positions and how a proposition bears on a claim or element."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, Position, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor

from .base_models import ReviewStatus, Revisioned


class LegalElement(Revisioned):
    """One legal requirement or issue within a claim, as reviewed for this proceeding.

    Not shipped as universal law: ``template_source`` records where a checklist
    came from (blank for the user's own), and ``review_status`` whether anyone
    has checked it against current law for this proceeding and stage.
    """

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="elements")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="children",
        help_text="Nested sub-element; must belong to the same claim",
    )
    label = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)
    jurisdiction = models.CharField(max_length=60, blank=True, default="BC")
    stage = models.CharField(max_length=120, blank=True, help_text="Procedural stage this was reviewed for")
    burden_party = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Party bearing the burden, once reviewed",
    )
    template_source = models.CharField(max_length=300, blank=True)
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["claim", "order", "id"]
        constraints = [models.CheckConstraint(condition=~Q(parent=models.F("id")), name="element_not_own_parent")]

    def __str__(self) -> str:
        return f"{self.claim} · {self.label}"


class FactualProposition(Revisioned):
    class DisputeState(models.TextChoices):
        UNKNOWN = "unknown", "Not yet known"
        UNDISPUTED = "undisputed", "Not disputed"
        DISPUTED = "disputed", "Disputed"
        ADMITTED = "admitted", "Admitted"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="propositions")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. P3")
    text = models.TextField(help_text="The proposition as the analyst states it")
    original_text = models.TextField(blank=True, help_text="Original wording, e.g. as pleaded; never rewritten")
    advanced_by = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="propositions",
        help_text="Party asserting it; blank for a neutral working proposition",
    )
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="propositions",
        help_text="Filed paragraph the original wording comes from",
    )
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.SET_NULL, related_name="propositions"
    )
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    dispute_state = models.CharField(max_length=10, choices=DisputeState.choices, default=DisputeState.UNKNOWN)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_proposition_local_id"),
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.text[:60]}"


class PropositionPosition(models.Model):
    """One party's response to a proposition, citing where they make it."""

    proposition = models.ForeignKey(FactualProposition, on_delete=models.CASCADE, related_name="positions")
    party = models.ForeignKey(ProceedingParty, on_delete=models.PROTECT, related_name="proposition_positions")
    stance = models.CharField(max_length=15, choices=Position.Stance.choices)
    summary = models.TextField(blank=True)
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="proposition_positions"
    )
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="proposition_positions",
        help_text="Passage where the position is taken, if not a pleading",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proposition", "id"]
        constraints = [
            # Amendments add a row citing the new paragraph; earlier rows stay reproducible.
            models.UniqueConstraint(
                fields=["proposition", "party", "paragraph"], condition=Q(paragraph__isnull=False),
                name="uniq_prop_position_paragraph",
            ),
        ]


class ElementProposition(models.Model):
    """How a proposition bears on a claim, and optionally on one element of it."""

    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        NECESSARY = "necessary", "Necessary"
        BACKGROUND = "background", "Background"

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="proposition_links")
    element = models.ForeignKey(
        LegalElement, null=True, blank=True, on_delete=models.CASCADE, related_name="proposition_links"
    )
    proposition = models.ForeignKey(FactualProposition, on_delete=models.CASCADE, related_name="links")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.SUPPORTS)
    reasoning = models.TextField(blank=True)
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["claim", "element", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["element", "proposition"], condition=Q(element__isnull=False), name="uniq_element_proposition"
            ),
            models.UniqueConstraint(
                fields=["claim", "proposition"], condition=Q(element__isnull=True), name="uniq_claim_proposition"
            ),
        ]
