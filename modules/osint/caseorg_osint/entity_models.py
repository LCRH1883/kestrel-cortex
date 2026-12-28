"""Stable evidence-backed observations and reversible pairwise identity reviews."""

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models


class Entity(models.Model):
    class Kind(models.TextChoices):
        PERSON = "person", "Person"
        ORGANIZATION = "organization", "Organization"
        PLACE = "place", "Place"
        DOCUMENT = "document", "Document"
        EVENT = "event", "Event"
        OTHER = "other", "Other"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, choices=Kind)
    label = models.CharField(max_length=240)
    aliases = ArrayField(models.CharField(max_length=240), default=list)
    namespace = models.CharField(max_length=512, blank=True)
    identifier = models.CharField(max_length=240, blank=True)
    # Comparison keys never replace the source spelling or the identifier shown to the analyst.
    name_keys = ArrayField(models.TextField(), default=list)
    identifier_key = models.CharField(max_length=64, blank=True)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT, related_name="+")
    identifier_anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT, related_name="+", null=True)
    record = models.OneToOneField("osint.PublicRecordRow", on_delete=models.PROTECT, related_name="+", null=True)
    request_id = models.UUIDField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("investigation", "request_id"), name="osint_entity_request")]
        indexes = [
            GinIndex(fields=["name_keys"], name="osint_entity_names"),
            models.Index(fields=("investigation", "kind", "identifier_key"), name="osint_entity_identifier"),
        ]


class EntityMatch(models.Model):
    class Decision(models.TextChoices):
        ACCEPT = "accept", "Accept"
        REJECT = "reject", "Keep separate"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.PROTECT)
    left = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="+")
    right = models.ForeignKey(Entity, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=8, choices=Decision)
    reason = models.CharField(max_length=500, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(left__lt=models.F("right")), name="osint_match_order"),
            models.UniqueConstraint(fields=("left", "right"), condition=models.Q(undone_at__isnull=True),
                                    name="osint_active_entity_match"),
        ]
