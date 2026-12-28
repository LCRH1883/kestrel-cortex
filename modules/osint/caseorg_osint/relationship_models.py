"""Analyst assertions between the stable entities observed in the source material."""

from django.db import models

from .report_models import Finding


class Relationship(models.Model):
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True, null=True)
    source = models.ForeignKey("osint.Entity", related_name="outgoing_assertions", on_delete=models.PROTECT)
    target = models.ForeignKey("osint.Entity", related_name="incoming_assertions", on_delete=models.PROTECT)
    kind = models.CharField(max_length=80)
    confidence = models.CharField(max_length=10, choices=Finding.Confidence, default=Finding.Confidence.UNASSESSED)
    note = models.TextField(blank=True, max_length=2000)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)
    retracted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["investigation", "request_id"], name="osint_relationship_request"),
            models.CheckConstraint(condition=~models.Q(source=models.F("target")), name="osint_distinct_endpoints"),
        ]


class RelationshipCitation(models.Model):
    relationship = models.ForeignKey(Relationship, related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["relationship", "anchor"], name="osint_relationship_citation"),
        ]
