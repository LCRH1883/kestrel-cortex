"""Investigation findings, their citations and the exact reports selected for sharing."""

from django.db import models


MAX_REPORT_FINDINGS = 40


class Finding(models.Model):
    class Confidence(models.TextChoices):
        UNASSESSED = "unassessed", "Unassessed"
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True, null=True)
    title = models.CharField(max_length=200)
    body = models.TextField(max_length=8000)
    confidence = models.CharField(max_length=10, choices=Confidence, default=Confidence.UNASSESSED)
    rationale = models.TextField(blank=True, max_length=2000)
    review_date = models.DateField(null=True, blank=True)
    archive_change_key = models.CharField(max_length=64, null=True, unique=True, editable=False)


class FindingCitation(models.Model):
    class CaptureSide(models.TextChoices):
        BASELINE = "baseline", "Baseline capture"
        COMPARISON = "comparison", "Comparison capture"

    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CONTRADICTS = "contradicts", "Contradicts"
        QUALIFIES = "qualifies", "Qualifies"

    finding = models.ForeignKey(Finding, related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)
    role = models.CharField(max_length=12, choices=Role)
    capture_side = models.CharField(max_length=10, choices=CaptureSide, blank=True, default="", db_default="")

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["finding", "anchor"], name="osint_unique_finding_anchor"),
        ]


class ReportRevision(models.Model):
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    # The exact recipient-visible fields, source locators and excerpts used to render the PDF.
    manifest = models.JSONField()
    preview_token = models.CharField(max_length=64)
    pdf = models.BinaryField(editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["investigation", "preview_token"], name="osint_unique_report_preview"),
        ]
