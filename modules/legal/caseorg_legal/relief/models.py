"""Relief sought in a proceeding, kept apart from claims.

One remedy can rest on several claims, and some (costs, interest) on none in particular:
an item with no claim links is general relief for the proceeding. Filed pleadings keep the
wording they were filed with in their own paragraph rows, so editing an item here never
changes a filed document.
"""

from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import (
    ClaimIssue,
    Joinder,
    PartyGroup,
    PleadingParagraph,
    Proceeding,
    ProceedingParty,
)


class ReliefSought(models.Model):
    class Kind(models.TextChoices):
        GENERAL_DAMAGES = "general_damages", "General damages"
        SPECIAL_DAMAGES = "special_damages", "Special damages"
        AGGRAVATED_DAMAGES = "aggravated_damages", "Aggravated damages"
        PUNITIVE_DAMAGES = "punitive_damages", "Punitive damages"
        DECLARATION = "declaration", "Declaration"
        INJUNCTION = "injunction", "Injunction"
        SPECIFIC_PERFORMANCE = "specific_performance", "Specific performance"
        ACCOUNTING = "accounting", "Accounting"
        INTEREST = "interest", "Interest"
        COSTS = "costs", "Costs"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        SOUGHT = "sought", "Sought"
        ABANDONED = "abandoned", "Abandoned"
        GRANTED = "granted", "Granted"
        GRANTED_IN_PART = "granted_part", "Granted in part"
        REFUSED = "refused", "Refused"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="relief_items")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. R3")
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.OTHER)
    wording = models.TextField(help_text="As it will appear in the pleading's relief section")
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="CAD")
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.SOUGHT)
    order = models.PositiveIntegerField(default=0)
    against_joinder = models.CharField(max_length=16, choices=Joinder.choices, default=Joinder.NOT_STATED)
    notes = models.TextField(blank=True)
    calculation = models.TextField(
        blank=True, default="", db_default="",
        help_text="How the amount is worked out; kept apart from the wording and from what the relief rests on",
    )
    # When taken from a pleading served on us: the paragraph of its relief part it came from.
    source_paragraph = models.ForeignKey(
        "register.ParagraphAnchor", null=True, blank=True, on_delete=models.SET_NULL, related_name="relief_items"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["proceeding", "order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_relief_local_id")
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.get_kind_display()}"

    @property
    def is_general(self) -> bool:
        return not self.claim_links.exists()


class ReliefClaim(models.Model):
    """Links a relief item to a claim it rests on."""

    relief = models.ForeignKey(ReliefSought, on_delete=models.CASCADE, related_name="claim_links")
    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="relief_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["relief", "claim"], name="uniq_relief_claim")
        ]


class ReliefParty(models.Model):
    """Who seeks a relief item, and who it is sought against: one party or a whole group."""

    class Relation(models.TextChoices):
        SOUGHT_BY = "sought_by", "Sought by"
        AGAINST = "against", "Against"

    relief = models.ForeignKey(ReliefSought, on_delete=models.CASCADE, related_name="party_links")
    relation = models.CharField(max_length=10, choices=Relation.choices)
    party = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="relief_links"
    )
    group = models.ForeignKey(
        PartyGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="relief_links"
    )
    # Empty for rows chosen before this field existed. Used to flag a party who joined a chosen
    # group afterwards.
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        verbose_name = "relief item"
        verbose_name_plural = "relief items"
        ordering = ["relief", "relation", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(party__isnull=False) & Q(group__isnull=True))
                | (Q(party__isnull=True) & Q(group__isnull=False)),
                name="relief_party_one_target",
            ),
            models.UniqueConstraint(
                fields=["relief", "relation", "party"], condition=Q(party__isnull=False),
                name="uniq_relief_party",
            ),
            models.UniqueConstraint(
                fields=["relief", "relation", "group"], condition=Q(group__isnull=False),
                name="uniq_relief_group",
            ),
        ]


class ReliefResponse(models.Model):
    """One responding party's stance on one relief item (e.g. Form 2, Division 2)."""

    class Stance(models.TextChoices):
        CONSENTS = "consents", "Consents"
        OPPOSES = "opposes", "Opposes"
        NO_POSITION = "no_position", "Takes no position"
        NOT_ANSWERED = "not_answered", "Not answered"

    relief = models.ForeignKey(ReliefSought, on_delete=models.CASCADE, related_name="responses")
    party = models.ForeignKey(ProceedingParty, on_delete=models.PROTECT, related_name="relief_responses")
    stance = models.CharField(max_length=14, choices=Stance.choices, default=Stance.NOT_ANSWERED)
    summary = models.TextField(blank=True)
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="relief_responses"
    )

    class Meta:
        verbose_name = "answer to relief"
        verbose_name_plural = "answers to relief"
        ordering = ["relief", "id"]
        constraints = [
            models.UniqueConstraint(fields=["relief", "party"], name="uniq_relief_response_per_party")
        ]
