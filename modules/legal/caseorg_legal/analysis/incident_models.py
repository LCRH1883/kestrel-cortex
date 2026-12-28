"""Incidents: named groups of chronology events, as one proceeding's work product."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding

from .base_models import Revisioned


class Incident(Revisioned):
    """A named group of events, as one proceeding's work product. Not an assumed wrong.

    Events are linked, never copied: one event may sit in several incidents,
    in different roles, and in incidents of different proceedings.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="incidents")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. INC-1")
    label = models.CharField(max_length=300)
    summary = models.TextField(blank=True, help_text="Neutral summary")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children",
        help_text="Larger incident this one is part of (same proceeding)",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_incident_local_id")]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.label}"


class IncidentEvent(models.Model):
    class Role(models.TextChoices):
        CORE = "core", "Core"
        CONTRIBUTING = "contributing", "Contributing condition"
        AFTERMATH = "aftermath", "Aftermath"
        COMPETING = "competing", "Competing account"
        CONTEXT = "context", "Context"

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name="memberships")
    event = models.ForeignKey("chronology.Event", on_delete=models.CASCADE, related_name="incident_memberships")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.CORE)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["incident", "id"]
        constraints = [models.UniqueConstraint(fields=["incident", "event"], name="uniq_incident_event")]
