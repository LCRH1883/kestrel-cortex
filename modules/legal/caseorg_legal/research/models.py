"""Case-law research through A2AJ (Access to Algorithmic Justice, York University).

This is the app's only outbound network feature, and it is off by default: the
app works fully offline until the user turns it on (ResearchSettings). Only
what the user typed (a search, a citation) and the chosen filters are sent;
never case content, evidence, notes or proceeding names. Every request that
reaches the network is logged (ResearchRequestLog).
"""

from django.conf import settings
from django.db import models


class ResearchSettings(models.Model):
    """Singleton (pk=1). Use ResearchSettings.load()."""

    a2aj_enabled = models.BooleanField(default=False, help_text="Allow searching and reading case law on A2AJ")
    ai_research_enabled = models.BooleanField(
        default=False, help_text="Also let AI assistants search and read case law on A2AJ (needs A2AJ on)"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "research settings"

    def __str__(self) -> str:
        return f"A2AJ {'enabled' if self.a2aj_enabled else 'disabled'}"

    @classmethod
    def load(cls) -> "ResearchSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class ResearchRequestLog(models.Model):
    """One outbound request to a research provider, successful or not."""

    class Action(models.TextChoices):
        SEARCH = "search", "Search"
        FETCH = "fetch", "Fetch"
        COVERAGE = "coverage", "Coverage"

    class Actor(models.TextChoices):
        USER = "user", "User"
        AI = "ai", "AI assistant"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    proceeding = models.ForeignKey(
        "cases.Proceeding", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    provider = models.CharField(max_length=20, default="a2aj")
    action = models.CharField(max_length=10, choices=Action.choices)
    query = models.CharField(max_length=500, blank=True, help_text="Exact text sent: the search or the citation")
    params = models.JSONField(default=dict, blank=True, help_text="Filters sent with the request")
    status_code = models.PositiveSmallIntegerField(null=True, blank=True, help_text="HTTP status; empty if none")
    result_count = models.PositiveIntegerField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    actor = models.CharField(max_length=4, choices=Actor.choices, default=Actor.USER)
    run_id = models.CharField(max_length=64, blank=True, help_text="AI run that made the request; blank for the user")
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=120, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"{self.provider} {self.action} {self.at:%Y-%m-%d %H:%M} ({'ok' if self.ok else 'failed'})"


class AuthorityProposal(models.Model):
    """A decision an AI assistant suggests saving as an authority. Nothing is saved until the user accepts.

    The text fields come from A2AJ and the AI: they are untrusted data, shown to
    the user, never acted on.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="authority_proposals")
    citation = models.CharField(max_length=200)
    name = models.CharField(max_length=300, blank=True)
    court = models.CharField(max_length=160, blank=True)
    date = models.DateField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True, help_text="A2AJ fields: citation2, url, dataset, "
                                "citing_cases_count")
    why = models.TextField(help_text="The AI's reason for suggesting it")
    suggested_pinpoints = models.JSONField(default=list, blank=True, help_text="[{start, end, proposition}]")
    claim = models.ForeignKey("cases.ClaimIssue", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    argument = models.ForeignKey("arguments.Argument", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    run_id = models.CharField(max_length=64, blank=True)
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=120, blank=True)
    idempotency_key = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True, help_text="The user's reason when rejecting")
    authority = models.ForeignKey(
        "authorities.Authority", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "idempotency_key"], condition=~models.Q(idempotency_key=""),
                name="uniq_authority_proposal_idempotency",
            )
        ]

    def __str__(self) -> str:
        return f"{self.citation} ({self.status})"


class TreatmentCheck(models.Model):
    """One check of the later cases citing a saved authority, as A2AJ listed them.

    A2AJ gives citations only (no names, dates or how the case was treated); the
    user records treatment in CitingCaseReview.
    """

    class Actor(models.TextChoices):
        USER = "user", "User"
        AI = "ai", "AI assistant"

    authority = models.ForeignKey("authorities.Authority", on_delete=models.CASCADE, related_name="treatment_checks")
    checked_at = models.DateTimeField(auto_now_add=True, db_index=True)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    actor = models.CharField(max_length=4, choices=Actor.choices, default=Actor.USER)
    citing_total = models.PositiveIntegerField(default=0, help_text="A2AJ's count of citing cases")
    citing = models.JSONField(default=list, blank=True, help_text="Citing citations, as A2AJ returned them")
    cited = models.JSONField(default=list, blank=True, help_text="Citations the authority itself cites")
    new_citations = models.JSONField(
        default=list, blank=True, help_text="Citing citations absent from the previous check (all, the first time)"
    )
    incomplete = models.BooleanField(default=False, help_text="More citing cases than the pages fetched")

    class Meta:
        ordering = ["-checked_at", "-id"]

    def __str__(self) -> str:
        return f"Treatment check of {self.authority_id} at {self.checked_at:%Y-%m-%d %H:%M}"


class CitingCaseReview(models.Model):
    """How a later case treated an authority, as the user read it. Shared across proceedings (it's about the law)."""

    class Treatment(models.TextChoices):
        FOLLOWED = "followed", "Followed"
        APPLIED = "applied", "Applied"
        CONSIDERED = "considered", "Considered"
        DISTINGUISHED = "distinguished", "Distinguished"
        DOUBTED = "doubted", "Doubted"
        NOT_FOLLOWED = "not_followed", "Not followed"
        OVERRULED = "overruled", "Overruled"
        REVERSED_ON_APPEAL = "reversed_on_appeal", "Reversed on appeal"
        AFFIRMED_ON_APPEAL = "affirmed_on_appeal", "Affirmed on appeal"
        IRRELEVANT = "irrelevant", "Irrelevant"

    NEGATIVE = ("doubted", "not_followed", "overruled", "reversed_on_appeal")

    authority = models.ForeignKey("authorities.Authority", on_delete=models.CASCADE, related_name="citing_reviews")
    citation = models.CharField(max_length=200)
    treatment = models.CharField(max_length=20, choices=Treatment.choices)
    note = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["authority", "citation"]
        constraints = [
            models.UniqueConstraint(fields=["authority", "citation"], name="uniq_citing_review"),
        ]

    def __str__(self) -> str:
        return f"{self.citation}: {self.treatment} ({self.authority_id})"
