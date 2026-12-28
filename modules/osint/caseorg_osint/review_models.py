"""Personal, installation-local searches and review decisions. No copied source text."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class SavedSearch(models.Model):
    class Target(models.TextChoices):
        ORIGINALS = "originals", "Original files"
        RECORDS = "records", "Public records"

    investigation = models.ForeignKey("osint.Investigation", on_delete=models.CASCADE)
    analyst = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    query = models.CharField(max_length=160)
    target = models.CharField(max_length=12, choices=Target)
    # A dataset filter follows its series through future editions, including changed mappings.
    series = models.UUIDField(null=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    baseline = models.PositiveBigIntegerField(default=0)
    checked_through = models.PositiveBigIntegerField(default=0)
    checked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint("investigation", "analyst", Lower("name"), name="osint_search_name"),
        ]


class SearchHit(models.Model):
    class State(models.TextChoices):
        EXISTING = "existing", "Existing"
        NEW = "new", "New"
        FOLLOWING = "following", "Follow up"
        REVIEWED = "reviewed", "Reviewed"
        DISMISSED = "dismissed", "Dismissed"

    search = models.ForeignKey(SavedSearch, on_delete=models.CASCADE, related_name="hits")
    acquisition = models.ForeignKey("osint.Acquisition", on_delete=models.CASCADE)
    record = models.ForeignKey("osint.PublicRecordRow", null=True, on_delete=models.CASCADE)
    page = models.PositiveIntegerField(null=True)
    visual_page = models.PositiveIntegerField(null=True)
    transcript_line = models.PositiveBigIntegerField(null=True)
    state = models.CharField(max_length=10, choices=State)
    note = models.TextField(max_length=1200, blank=True)
    follow_up_on = models.DateField(null=True)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("search", "acquisition", "record"), nulls_distinct=False,
                                    name="osint_search_hit"),
            models.CheckConstraint(condition=models.Q(record__isnull=True) | models.Q(page__isnull=True),
                                   name="osint_hit_location"),
            models.CheckConstraint(condition=models.Q(follow_up_on__isnull=True) | models.Q(state="following"),
                                   name="osint_follow_up_state"),
        ]
        indexes = [models.Index(fields=["search", "state", "acquisition"], name="osint_hit_inbox")]


class FindingReview(models.Model):
    """A private decision on one precise finding and its assessed citations."""

    finding = models.ForeignKey("osint.Finding", on_delete=models.CASCADE)
    analyst = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    fingerprint = models.CharField(max_length=64)
    note = models.TextField(max_length=1200, blank=True)
    next_on = models.DateField(null=True)
    reviewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("finding", "analyst"), name="osint_analyst_review")]


class EvidenceFlag(models.Model):
    """A personal follow-up on one preserved version or one specific saved citation."""

    analyst = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    acquisition = models.ForeignKey("osint.Acquisition", on_delete=models.CASCADE)
    anchor = models.ForeignKey("osint.SourceAnchor", on_delete=models.CASCADE, null=True)
    note = models.TextField(max_length=1200, blank=True)
    due_on = models.DateField(null=True)
    completed_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("analyst", "acquisition", "anchor"), nulls_distinct=False,
                                    name="osint_evidence_flag"),
        ]
