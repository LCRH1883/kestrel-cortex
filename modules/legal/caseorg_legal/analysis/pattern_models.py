"""Pattern hypotheses and the events or incidents weighed for or against them."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor

from .base_models import Revisioned
from .incident_models import Incident


class PatternHypothesis(Revisioned):
    """A proposed pattern across incidents or events, with reviewed inclusion criteria.

    Not a confirmed finding: a cluster, co-occurrence or recurrent party never becomes "coordinated conduct". Each
    member says whether it is a candidate instance, a reviewed instance, a counterexample or context, and why.
    """

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        UNDER_REVIEW = "under_review", "Under review"
        REVIEWED = "reviewed", "Reviewed"
        SET_ASIDE = "set_aside", "Set aside"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="pattern_hypotheses")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. PAT-1")
    label = models.CharField(max_length=300)
    proposition = models.TextField(help_text="What the pattern would be, stated neutrally")
    criteria = models.TextField(blank=True, help_text="Inclusion criteria an instance must meet")
    rationale = models.TextField(blank=True)
    proponent = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.SET_NULL, related_name="pattern_hypotheses"
    )
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PROPOSED)
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="pattern_hypotheses"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_pattern_local_id")
        ]


class PatternMember(models.Model):
    class Relation(models.TextChoices):
        CANDIDATE = "candidate", "Candidate instance"
        REVIEWED = "reviewed", "Reviewed instance"
        COUNTEREXAMPLE = "counterexample", "Counterexample"
        CONTEXT = "context", "Context"

    pattern = models.ForeignKey(PatternHypothesis, on_delete=models.CASCADE, related_name="members")
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="pattern_memberships"
    )
    incident = models.ForeignKey(
        Incident, null=True, blank=True, on_delete=models.CASCADE, related_name="pattern_memberships"
    )
    relation = models.CharField(max_length=15, choices=Relation.choices, default=Relation.CANDIDATE)
    explanation = models.TextField(blank=True, help_text="Why it fits, or does not fit, the criteria")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="pattern_members",
        help_text="Cited passage for the explanation, if any",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pattern", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=False, incident__isnull=True) | Q(event__isnull=True, incident__isnull=False),
                name="pattern_member_one_target",
            ),
            models.UniqueConstraint(
                fields=["pattern", "event"], condition=Q(event__isnull=False), name="uniq_pattern_member_event"
            ),
            models.UniqueConstraint(
                fields=["pattern", "incident"], condition=Q(incident__isnull=False), name="uniq_pattern_member_incident"
            ),
        ]
