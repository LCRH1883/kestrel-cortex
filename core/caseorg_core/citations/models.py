"""Source anchors: the exact, versioned passage a citation points to.

Shared contract used by evidence uses, notes/drafts, binder placements,
snippets and search results. An Anchor is immutable once created.

Offsets are zero-based, half-open Unicode code-point offsets into
SourceBlock.text of the *pinned* extraction run. Rectangles use the same
convention as SourceBlock.words: normalized 0..1 to the displayed page
(crop box after /Rotate), origin top-left.
"""

from django.conf import settings
from django.db import models

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, Rendition


class Anchor(models.Model):
    class Kind(models.TextChoices):
        TEXT = "text", "Text selection"
        REGION = "region", "Page region (no text)"
        PAGES = "pages", "Whole page(s)"

    class Origin(models.TextChoices):
        EMBEDDED = "embedded", "Embedded text"
        OCR = "ocr", "OCR"
        MIXED = "mixed", "Embedded + OCR"
        TRANSCRIPTION = "transcription", "Manual transcription"

    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="anchors")
    run = models.ForeignKey(
        ExtractionRun, null=True, blank=True, on_delete=models.PROTECT, related_name="anchors",
        help_text="Text generation the offsets refer to (null for region-only anchors)",
    )
    rendition = models.ForeignKey(
        Rendition, null=True, blank=True, on_delete=models.PROTECT, related_name="anchors",
        help_text="Displayed copy the rectangles refer to; null means the original",
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    # Ordered segments, one per block/page touched:
    # [{"block_id": int, "page": int, "start": int, "end": int, "rects": [[x0, top, x1, bottom], ...]}]
    segments = models.JSONField(default=list)
    page_start = models.PositiveIntegerField(null=True, blank=True)
    page_end = models.PositiveIntegerField(null=True, blank=True)
    quote = models.TextField(blank=True, help_text="Authoritative text resolved by the server, source order")
    quote_sha256 = models.CharField(max_length=64, blank=True)
    prefix = models.CharField(max_length=200, blank=True)
    suffix = models.CharField(max_length=200, blank=True)
    origin = models.CharField(max_length=15, choices=Origin.choices, default=Origin.EMBEDDED)
    description = models.TextField(blank=True, help_text="Required for region anchors without text")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"Anchor {self.id} on {self.version} p.{self.page_start}"


class SourceComment(models.Model):
    class Category(models.TextChoices):
        NOTE = "note", "Note"
        QUESTION = "question", "Question"
        ISSUE = "issue", "Issue / Discrepancy"
        FOLLOWUP = "followup", "Follow-up"

    proceeding = models.ForeignKey(
        "cases.Proceeding", on_delete=models.PROTECT, related_name="source_comments"
    )
    anchor = models.ForeignKey(Anchor, on_delete=models.PROTECT, related_name="comments")
    body = models.TextField()
    category = models.CharField(max_length=16, choices=Category.choices, default=Category.NOTE)
    resolved = models.BooleanField(default=False)
    saved_note_id = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["anchor__page_start", "created_at", "id"]

    def __str__(self) -> str:
        return f"SourceComment {self.id} on Anchor {self.anchor_id}"
