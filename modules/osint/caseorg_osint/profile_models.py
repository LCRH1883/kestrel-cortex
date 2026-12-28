"""Cited attributes belong to one entity observation even when identity decisions change."""

from django.db import models

from .report_models import Finding


class EntityAttribute(models.Model):
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    entity = models.ForeignKey("osint.Entity", related_name="attributes", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    value = models.TextField(max_length=2000)
    confidence = models.CharField(max_length=10, choices=Finding.Confidence, default=Finding.Confidence.UNASSESSED)
    note = models.TextField(max_length=2000, blank=True)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    retracted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("investigation", "request_id"), name="osint_attribute_request"),
        ]


class AttributeCitation(models.Model):
    attribute = models.ForeignKey(EntityAttribute, related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=("attribute", "anchor"), name="osint_attribute_citation"),
        ]
