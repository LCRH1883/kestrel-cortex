"""Acquisition receipts, pinned readings, and citations to preserved originals."""
from bisect import bisect_left, bisect_right
from datetime import timezone
from uuid import uuid4

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Value

from .recordings import clock


class Acquisition(models.Model):
    class Kind(models.TextChoices):
        FILE = "file", "Original file"
        BROWSER = "browser", "Browser capture"
        DATASET = "dataset", "Public-record dataset"
        WACZ = "wacz", "WACZ web archive"

    kind = models.CharField(max_length=12, choices=Kind, default=Kind.FILE, db_default="file")
    investigation = models.ForeignKey("osint.Investigation", on_delete=models.PROTECT)
    source_reference = models.ForeignKey("osint.EvidenceReference", null=True, blank=True, on_delete=models.PROTECT)
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    series = models.UUIDField(default=uuid4, editable=False)
    version = models.PositiveIntegerField()
    request_id = models.UUIDField()
    request_fingerprint = models.CharField(max_length=64)
    title = models.CharField(max_length=240)
    filename = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    url = models.URLField(max_length=2048, blank=True)
    publisher = models.CharField(max_length=240, blank=True)
    limitations = models.TextField(blank=True)
    captured_at = models.DateTimeField()
    published_at = models.DateTimeField(null=True, blank=True)
    observed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    collector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    text_status = models.CharField(max_length=12)
    page_count = models.PositiveIntegerField(default=0)
    reading_note = models.TextField(blank=True, default="", db_default="")
    # An attachment saved from a preserved email. The note outlives the email if that is deleted.
    attached_to = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="attachments")
    attachment_part = models.CharField(max_length=60, blank=True, default="", db_default="")
    origin_note = models.TextField(blank=True, default="", db_default="")
    read_allowed = models.BooleanField(default=True)
    report_allowed = models.BooleanField(default=False)
    trashed_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("investigation", "request_id"), name="osint_unique_capture_request"),
            models.UniqueConstraint(fields=("investigation", "series", "version"), name="osint_unique_capture_version"),
        ]


class SourcePage(models.Model):
    acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    text = models.TextField()
    label = models.CharField(max_length=200, blank=True, default="", db_default="")
    rows = models.JSONField(default=list, db_default=Value([], models.JSONField()))

    class Meta:
        constraints = [models.UniqueConstraint(fields=("acquisition", "number"), name="osint_unique_capture_page")]

    def place(self, start, end):
        """Name a passage by its sheet and rows, or by the part of the document it came from."""
        if not self.rows:
            return self.label
        offsets = [offset for offset, _ in self.rows]
        first = self.rows[max(0, bisect_right(offsets, start) - 1)][1]
        last = self.rows[max(0, bisect_left(offsets, end) - 1)][1]
        return f"{self.label}, row {first}" if first == last else f"{self.label}, rows {first}–{last}"


class VisualReading(models.Model):
    """Machine text kept apart from the original embedded reading and all verbatim quotes."""

    acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    preview_sha256 = models.CharField(max_length=64)
    text = models.TextField()
    lines = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("acquisition", "number"), name="osint_visual_reading")]


class ReadingFingerprint(models.Model):
    """Comparison indexes derived from the pinned reading."""

    acquisition = models.OneToOneField(Acquisition, primary_key=True, on_delete=models.CASCADE,
                                       related_name="reading_fingerprint")
    digest = models.CharField(max_length=64, db_index=True, blank=True)
    passages = ArrayField(models.CharField(max_length=64), default=list)

    class Meta:
        indexes = [GinIndex(fields=["passages"], name="osint_passage_digests")]


class SourceAnchor(models.Model):
    acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT)
    kind = models.CharField(max_length=8)
    page = models.PositiveIntegerField(null=True)
    # Characters in a page of text, or milliseconds in a recording ("media").
    start = models.PositiveIntegerField(null=True)
    end = models.PositiveIntegerField(null=True)
    csv_record = models.PositiveIntegerField(null=True)
    csv_column = models.PositiveSmallIntegerField(null=True)
    archive_url = models.TextField(null=True, editable=False)
    archive_captured_at = models.DateTimeField(null=True, editable=False)
    archive_response_at = models.DateTimeField(null=True, editable=False)
    region = models.JSONField(null=True, editable=False)
    region_png = models.BinaryField(null=True, editable=False)
    quote = models.TextField(blank=True)
    place = models.CharField(max_length=260, blank=True, default="", db_default="", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["acquisition", "page"], condition=models.Q(kind="wacz"),
                                    name="osint_wacz_page_anchor"),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and self.kind == "text":
            page = SourcePage.objects.filter(acquisition_id=self.acquisition_id, number=self.page).first()
            self.place = page.place(self.start, self.end) if page else ""
        super().save(*args, **kwargs)

    @staticmethod
    def _utc(value):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @property
    def locator(self):
        if self.kind == "file":
            return "Entire file"
        if self.kind == "media":
            return f"Recording {clock(self.start)}–{clock(self.end)}"
        if self.kind == "region":
            box = self.region
            return (f"Page {self.page} · Region {box['x']}, {box['y']} · {box['width']} × {box['height']} px "
                    f"on {box['page_width']} × {box['page_height']}")
        if self.kind == "csv":
            return self.acquisition.public_dataset.locator(self.csv_record, self.csv_column)
        if self.kind == "wacz":
            label = f"Archive page {self.page} · {self.archive_url} · {self._utc(self.archive_captured_at)}"
            if self.archive_response_at is None:
                return f"{label} · No matching response"
            if self.archive_response_at != self.archive_captured_at:
                return f"{label} · Response {self._utc(self.archive_response_at)}"
            return label
        return f"{self.place or f'Page {self.page}'}, characters {self.start + 1}–{self.end}"
