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
        MEDIA = "media", "Time range (audio or video)"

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
    # Media anchors: [{"start_s": float, "end_s": float}] seconds into the recording (citations.media)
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


class AnchorTag(models.Model):
    """A descriptive tag (review.Tag) on a passage, within one proceeding. Tags on whole items are review.ItemTag."""

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="+")
    anchor = models.ForeignKey(Anchor, on_delete=models.PROTECT, related_name="tags")
    tag = models.ForeignKey("review.Tag", on_delete=models.PROTECT, related_name="anchor_tags")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["tag__name", "id"]
        constraints = [models.UniqueConstraint(fields=["anchor", "tag", "proceeding"], name="uniq_anchor_tag")]

    def __str__(self) -> str:
        return f"AnchorTag {self.tag_id} on Anchor {self.anchor_id}"


class AnchorCarry(models.Model):
    """What happened to a passage when its item's file was replaced (``citations.carry``).

    MOVED: the same text was found in the new version; ``new_anchor`` pins it there and the passage's notes, tags
    and links were moved onto it. Any other status: it stays on the earlier version and is listed for a person to
    check. Written once per passage and new version; never changed."""

    class Status(models.TextChoices):
        MOVED = "moved", "Moved to the new version"
        NOT_FOUND = "not_found", "Text not found in the new version"
        REGION = "region", "Picture area: check by hand"
        SEVERAL = "several", "The words fit more than one place"
        FOUND = "found", "Same words found, nothing moved"

    old_anchor = models.ForeignKey(Anchor, on_delete=models.PROTECT, related_name="carries")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="anchor_carries",
                                help_text="The new version the passage was looked for in")
    new_anchor = models.ForeignKey(Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="carried_from")
    status = models.CharField(max_length=10, choices=Status.choices)
    moved = models.JSONField(default=dict, blank=True, help_text="{kind: count} of records moved onto new_anchor")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version", "id"]
        constraints = [models.UniqueConstraint(fields=["old_anchor", "version"], name="uniq_anchor_carry")]

    def __str__(self) -> str:
        return f"Anchor {self.old_anchor_id} → {self.version}: {self.status}"
