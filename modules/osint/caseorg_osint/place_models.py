"""Analyst-observed locations and citations to the originals that support them."""

from django.db import models

from .report_models import Finding


MAX_RADIUS_KM = 20_000


class PlaceObservation(models.Model):
    class Precision(models.TextChoices):
        POINT = "point", "Point"
        AREA = "area", "Approximate area"
        UNKNOWN = "unknown", "Unknown location"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True, null=True)
    entity = models.ForeignKey("osint.Entity", null=True, blank=True, on_delete=models.PROTECT)
    event = models.ForeignKey("osint.TimelineEvent", null=True, blank=True, on_delete=models.PROTECT)
    title = models.CharField(max_length=240)
    precision = models.CharField(max_length=8, choices=Precision)
    latitude = models.FloatField(null=True)
    longitude = models.FloatField(null=True)
    radius_km = models.FloatField(null=True)
    confidence = models.CharField(max_length=10, choices=Finding.Confidence, default=Finding.Confidence.UNASSESSED)
    note = models.TextField(max_length=2000, blank=True)
    request_id = models.UUIDField()
    creation_fingerprint = models.CharField(max_length=64)
    retracted_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["investigation", "title", "id"], name="osint_place_order")]
        constraints = [
            models.UniqueConstraint(fields=["investigation", "request_id"], name="osint_place_request"),
            models.CheckConstraint(
                condition=models.Q(precision="unknown", latitude__isnull=True, longitude__isnull=True,
                                   radius_km__isnull=True)
                | (models.Q(latitude__isnull=False, latitude__range=(-90, 90),
                            longitude__isnull=False, longitude__range=(-180, 180))
                   & (models.Q(precision="point", radius_km__isnull=True)
                      | models.Q(precision="area", radius_km__isnull=False,
                                 radius_km__gt=0, radius_km__lte=MAX_RADIUS_KM))),
                name="osint_place_geometry",
            ),
        ]


class PlaceCitation(models.Model):
    place = models.ForeignKey(PlaceObservation, related_name="citations", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.PROTECT)

    class Meta:
        ordering = ("pk",)
        constraints = [models.UniqueConstraint(fields=["place", "anchor"], name="osint_place_citation")]
