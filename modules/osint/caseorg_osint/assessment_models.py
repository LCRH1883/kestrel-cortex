"""Analyst reviews of the reliability and origin of individual source captures."""

from django.conf import settings
from django.db import models
from django.db.models import F


class SourceAssessment(models.Model):
    class Rating(models.TextChoices):
        UNASSESSED = "unassessed", "Unassessed"
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    acquisition = models.OneToOneField("osint.Acquisition", primary_key=True, related_name="assessment",
                                       on_delete=models.CASCADE)
    rating = models.CharField(max_length=10, choices=Rating, default=Rating.UNASSESSED)
    rationale = models.TextField(max_length=2000, blank=True)
    origin = models.CharField(max_length=512, blank=True)
    assessed_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)


def assessment_map(original_ids):
    """Read reviews in one query for acquisitions already scoped to the caller and destination."""
    result = {pk: {"rating": SourceAssessment.Rating.UNASSESSED, "rationale": "", "origin": "",
                   "assessed_by": None, "updated_at": None} for pk in original_ids}
    rows = SourceAssessment.objects.filter(acquisition_id__in=result).values(
        "acquisition_id", "rating", "rationale", "origin", "updated_at", analyst=F("assessed_by__username"),
    )
    for row in rows:
        key = row.pop("acquisition_id")
        row["assessed_by"] = row.pop("analyst")
        row["updated_at"] = row["updated_at"].isoformat()
        result[key] = row
    return result
