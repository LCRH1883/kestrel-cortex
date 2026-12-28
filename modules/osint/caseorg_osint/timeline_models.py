"""Analyst-dated events and their citations to preserved originals."""

from django.db import models

from .report_models import Finding


class TimelineEvent(models.Model):
    class Precision(models.TextChoices):
        DAY = "day", "Day"
        MONTH = "month", "Month"
        YEAR = "year", "Year"
        RANGE = "range", "Date range"
        UNKNOWN = "unknown", "Unknown"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True, null=True)
    relationship = models.ForeignKey("osint.Relationship", null=True, blank=True, on_delete=models.PROTECT)
    title = models.CharField(max_length=240)
    precision = models.CharField(max_length=8, choices=Precision)
    date_start = models.DateField(null=True, blank=True)
    date_end = models.DateField(null=True, blank=True)
    approximate = models.BooleanField(default=False)
    confidence = models.CharField(max_length=10, choices=Finding.Confidence, default=Finding.Confidence.UNASSESSED)
    note = models.TextField(blank=True, max_length=2000)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)
    retracted_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["investigation", "date_start", "id"], name="osint_timeline_order")]
        constraints = [
            models.UniqueConstraint(fields=["investigation", "request_id"], name="osint_timeline_request"),
            models.CheckConstraint(
                condition=models.Q(precision="unknown", date_start__isnull=True, date_end__isnull=True,
                                   approximate=False)
                | models.Q(precision__in=("day", "month", "year", "range"), date_start__isnull=False,
                           date_end__isnull=False, date_end__gte=models.F("date_start")),
                name="osint_timeline_period",
            ),
        ]


class TimelineEventCitation(models.Model):
    event = models.ForeignKey(TimelineEvent, related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["event", "anchor"], name="osint_timeline_citation"),
        ]
