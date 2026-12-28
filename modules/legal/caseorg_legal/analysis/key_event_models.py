"""A person's reviewed priority for an event or incident."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .base_models import Revisioned
from .incident_models import Incident
from .proposition_models import LegalElement


class KeyEventReview(Revisioned):
    """A user's reviewed materiality priority for one event or incident in one proceeding.

    Stored apart from the structural indicators and never derived from them: a low-degree event may be the most
    material one. "Not material" and "Deferred" record a dismissal or deferral of a key-event candidate, with the
    explanation as the rationale. Never a finding.
    """

    class Priority(models.TextChoices):
        HIGH = "high", "High priority"
        MEDIUM = "medium", "Medium priority"
        LOW = "low", "Low priority"
        DEFERRED = "deferred", "Deferred"
        NOT_MATERIAL = "not_material", "Not material"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="key_event_reviews")
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="key_event_reviews"
    )
    incident = models.ForeignKey(
        Incident, null=True, blank=True, on_delete=models.CASCADE, related_name="key_event_reviews"
    )
    priority = models.CharField(max_length=12, choices=Priority.choices)
    explanation = models.TextField(blank=True, help_text="Why; for a dismissal or deferral, the rationale")
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="key_event_reviews"
    )
    elements = models.ManyToManyField(LegalElement, blank=True, related_name="key_event_reviews")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=False, incident__isnull=True) | Q(event__isnull=True, incident__isnull=False),
                name="key_event_review_one_target",
            ),
            models.UniqueConstraint(
                fields=["proceeding", "event"], condition=Q(event__isnull=False), name="uniq_key_event_review_event"
            ),
            models.UniqueConstraint(
                fields=["proceeding", "incident"], condition=Q(incident__isnull=False),
                name="uniq_key_event_review_incident",
            ),
        ]
