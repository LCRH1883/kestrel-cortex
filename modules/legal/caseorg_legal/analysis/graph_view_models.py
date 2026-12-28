"""Saved relationship-map and proof-map views, and where each node was put."""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding

from .base_models import Revisioned


class GraphView(Revisioned):
    """A saved, private relationship-map view: what to show and how it was laid out.

    Stores a request (roots, cases, filters), never data or permission: opening
    it re-runs the projection under the scope in force at that moment.
    """

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="graph_views")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="graph_views")
    name = models.CharField(max_length=200)
    class Kind(models.TextChoices):
        RELATIONSHIP = "relationship", "Relationship map"
        PROOF = "proof", "Proof map"

    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.RELATIONSHIP)
    config = models.JSONField(default=dict, help_text="roots, compare, mode, depth, filters")

    class Meta:
        ordering = ["proceeding", "name", "id"]


class GraphLayoutPosition(models.Model):
    """Where the user put one node in a saved view. Presentation only."""

    view = models.ForeignKey(GraphView, on_delete=models.CASCADE, related_name="positions")
    node_id = models.CharField(max_length=80)
    x = models.FloatField()
    y = models.FloatField()
    pinned = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["view", "node_id"], name="uniq_view_node")]
