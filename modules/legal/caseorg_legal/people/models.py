"""A person's or organization's involvement in one case, other than as a party to the claim.

Parties to the claim stay in ``cases.ProceedingParty`` (pleadings and claims point there).
``CaseRole`` adds everyone else: lawyers and who they act for, witnesses, experts, custodians,
professionals and people only mentioned.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty


class CaseRole(models.Model):
    class Role(models.TextChoices):
        LAWYER = "lawyer", "Lawyer"
        WITNESS = "witness", "Witness"
        EXPERT = "expert", "Expert"
        CUSTODIAN = "custodian", "Custodian (records came from them)"
        PROFESSIONAL = "professional", "Professional or other involved"
        MENTIONED = "mentioned", "Mentioned only"
        OTHER = "other", "Other"

    class Side(models.TextChoices):
        OURS = "ours", "Our side"
        OPPOSING = "opposing", "Opposing"
        NEUTRAL = "neutral", "Neutral"
        UNKNOWN = "unknown", "Not known"

    class Connection(models.TextChoices):
        PARTICIPANT = "participant", "Took part"
        OUTSIDE = "outside", "Outside (only talked about)"

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        CONFIRMED = "confirmed", "Confirmed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="case_roles")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="case_roles")
    role = models.CharField(max_length=14, choices=Role.choices)
    title = models.CharField(max_length=120, blank=True, help_text="e.g. Counsel, Agent, Treating physician")
    side = models.CharField(max_length=10, choices=Side.choices, default=Side.UNKNOWN)
    connection = models.CharField(max_length=12, choices=Connection.choices, default=Connection.PARTICIPANT)
    acts_for = models.ManyToManyField(
        ProceedingParty, blank=True, related_name="represented_by", help_text="For lawyers and agents"
    )
    firm = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.PROTECT, related_name="firm_roles",
        help_text="The lawyer's firm (an organization)",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CONFIRMED)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True, help_text="e.g. when a lawyer stopped acting")
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "role", "valid_to", "id"]
        # Named for how a party sees it: the rows that act for a party are its lawyers or agents.
        verbose_name = "lawyer or agent"
        verbose_name_plural = "lawyers or agents"

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.party} · {self.get_role_display()}"

    @property
    def is_current(self) -> bool:
        from django.utils import timezone

        return self.valid_to is None or self.valid_to >= timezone.localdate()


class CasePersonNote(models.Model):
    """Why one person matters in one case, in the user's own words. Never shown in another case or printed.

    Merging two people keeps both texts: the merged record's stays on it, and is offered beside the
    kept record's until ``added_at`` says it was added to it (``case_note``).
    """

    WHY_MAX = 2000
    stays_on_merge = True  # cases.merge

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="person_notes")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="case_notes")
    why = models.TextField(blank=True, default="", db_default="", max_length=WHY_MAX)
    added_at = models.DateTimeField(null=True, blank=True, help_text="When it was added to the kept record's text")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "note on why they matter"
        verbose_name_plural = "notes on why they matter"
        constraints = [models.UniqueConstraint(fields=["proceeding", "party"], name="uniq_case_person_note")]

    def __str__(self) -> str:
        return f"{self.proceeding_id} · {self.party_id}"
