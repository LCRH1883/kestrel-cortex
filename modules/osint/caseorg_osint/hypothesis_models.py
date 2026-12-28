"""Competing explanations and an analyst's assessment of each linked finding."""

from django.db import models

from .report_models import Finding, FindingCitation


class Hypothesis(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        FAVOURED = "favoured", "Favoured"
        INCONCLUSIVE = "inconclusive", "Inconclusive"
        REJECTED = "rejected", "Rejected"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    rationale = models.TextField(max_length=4000, blank=True)
    gaps = models.TextField(max_length=2000, blank=True)
    confidence = models.CharField(max_length=10, choices=Finding.Confidence, default=Finding.Confidence.UNASSESSED)
    status = models.CharField(max_length=12, choices=Status, default=Status.OPEN)
    revision = models.PositiveIntegerField(default=1)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    retracted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["investigation", "request_id"], name="osint_hypothesis_request"),
        ]


class HypothesisFinding(models.Model):
    hypothesis = models.ForeignKey(Hypothesis, related_name="links", on_delete=models.CASCADE)
    finding = models.ForeignKey(Finding, on_delete=models.PROTECT)
    role = models.CharField(max_length=12, choices=FindingCitation.Role)
    note = models.TextField(max_length=1000, blank=True)
    finding_token = models.CharField(max_length=64)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["hypothesis", "finding"], name="osint_hypothesis_finding"),
        ]


class HypothesisSource(models.Model):
    """An assessed citation remains an access dependency if its finding later changes."""

    link = models.ForeignKey(HypothesisFinding, related_name="sources", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["link", "anchor"], name="osint_hypothesis_source"),
        ]
