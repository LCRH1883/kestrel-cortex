"""Derived renditions, extraction runs and the text blocks anchors point into.

An ExtractionRun is one generation of text for one document version. Blocks
are published only when the whole run succeeds (status READY), so a reader
never mixes pages from different generations. Older generations are kept so
anchors that cite them still resolve.
"""

from django.conf import settings
from django.db import models

from caseorg_core.documents.models import Blob, DocumentVersion


class Rendition(models.Model):
    """A derived file, such as an OCR reading copy of a scanned PDF."""

    class Kind(models.TextChoices):
        OCR_PDF = "ocr_pdf", "Searchable OCR copy"
        FIXED_PDF = "fixed_pdf", "Fixed PDF rendering"
        SAFE_HTML = "safe_html", "Sanitized HTML preview"
        CHAT_JSONL = "chat_jsonl", "Normalised chat working copy (JSON lines)"

    source_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="renditions")
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    pipeline_version = models.CharField(max_length=40)
    options = models.JSONField(default=dict)
    tool_versions = models.JSONField(default=dict)
    produced_by = models.ForeignKey(
        "ExtractionRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="outputs",
        help_text="Generation that made this file (lineage)",
    )
    created_at = models.DateTimeField(auto_now_add=True)


MAIL_DISPATCH = {DocumentVersion.Kind.EMAIL: "email-dispatch", DocumentVersion.Kind.MAILBOX: "mailbox-dispatch"}


class ExtractionRun(models.Model):
    @classmethod
    def readings(cls):
        """Mail handoffs track a job. Only the separate published run holds pages and text."""
        return cls.objects.exclude(profile__in=MAIL_DISPATCH.values())

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        RUNNING = "running", "Processing"
        READY = "ready", "Ready"
        NEEDS_REVIEW = "needs_review", "Needs review"
        FAILED = "failed", "Failed"
        UNSUPPORTED = "unsupported", "Not processed yet"

    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="extraction_runs")
    generation = models.PositiveIntegerField()
    profile = models.CharField(max_length=40, help_text="Pipeline + options identifier")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    rendition = models.ForeignKey(
        Rendition, null=True, blank=True, on_delete=models.PROTECT, related_name="runs",
        help_text="Displayed copy the text was taken from; null means the original",
    )
    page_count = models.PositiveIntegerField(null=True, blank=True)
    ocr_pages = models.JSONField(default=list, help_text="1-based pages whose text came from OCR")
    languages = models.CharField(max_length=40, default="eng+kor")
    tool_versions = models.JSONField(default=dict)
    details = models.JSONField(
        default=dict, blank=True,
        help_text="Format facts: encoding, line endings, rendering profile, omitted resources. Never evidence text.",
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    failed_step = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=300, blank=True, help_text="Operational message; never evidence text")
    queued_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["version", "-generation"]
        constraints = [
            models.UniqueConstraint(fields=["version", "generation"], name="uniq_run_generation")
        ]


class WorkbookReview(models.Model):
    """One local, pending approval for a new reading. Never transport worker authority to a peer."""

    run = models.OneToOneField(ExtractionRun, primary_key=True, on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    source_hash = models.CharField(max_length=64)
    include = models.JSONField()


class PdfReadingPreview(models.Model):
    """Unpublished, proceeding-scoped output, never an extraction generation."""

    class State(models.TextChoices):
        PENDING = "pending"
        RUNNING = "running"
        READY = "ready"
        FAILED = "failed"
        CANCELED = "canceled"

    parent = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    page = models.PositiveIntegerField()
    engine = models.CharField(max_length=6)
    state = models.CharField(max_length=8, choices=State.choices, default=State.PENDING)
    source_hash = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["parent", "proceeding", "actor", "page", "engine"],
                                    name="unique_pdf_page_review"),
            models.UniqueConstraint(models.Value(1), condition=models.Q(state__in=["running", "canceled"]),
                                    name="single_pdf_review_worker"),
        ]


class SourceBlock(models.Model):
    """Text of one page (PDF, fixed PDF rendering, OCR copy) or one section (HTML,
    Markdown, DOCX paragraph or table cell, email part), with word geometry for pages.

    Offsets are zero-based, half-open Unicode code-point offsets into `text`.
    Each word in `words` is [start, end, x0, top, x1, bottom], where the box is
    normalized to 0..1 of the displayed page (the crop box after /Rotate is
    applied), origin top-left: multiply by the PDF.js viewport size to draw.

    Page blocks have `page` set and block_type "page". Section blocks have
    page=None, a `block_key` that is stable for the same bytes and pipeline
    (an lxml path, a DOCX paragraph/table-cell index, a Markdown start line),
    their heading path and, for Markdown, 1-based inclusive source lines.
    Email parts (correspondence) are section blocks without a key. A DOCX run holds both: pages of the fixed PDF (what anchors cite) and
    semantic sections (what search reads); `page_hint` says where a section
    was found in the fixed PDF.
    """

    class Origin(models.TextChoices):
        EMBEDDED = "embedded", "Embedded text"
        OCR = "ocr", "OCR"

    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="blocks")
    order = models.PositiveIntegerField()
    page = models.PositiveIntegerField(null=True, blank=True, help_text="1-based physical page")
    printed_label = models.CharField(max_length=30, blank=True)
    origin = models.CharField(max_length=10, choices=Origin.choices)
    text = models.TextField()
    search_text = models.TextField(help_text="Normalized copy for search; display uses `text`")
    words = models.JSONField(default=list)
    page_width = models.FloatField(null=True, blank=True)
    page_height = models.FloatField(null=True, blank=True)
    rotation = models.PositiveSmallIntegerField(default=0)
    geometry = models.JSONField(default=dict, help_text="mediabox, cropbox, coordinate convention")
    block_key = models.CharField(max_length=200, blank=True, help_text="Stable section id; blank for pages")
    block_type = models.CharField(max_length=20, blank=True, help_text="page, heading, paragraph, list_item, table_cell, ...")
    heading_path = models.JSONField(default=list, blank=True)
    line_start = models.PositiveIntegerField(null=True, blank=True, help_text="1-based first source line")
    line_end = models.PositiveIntegerField(null=True, blank=True, help_text="1-based last source line")
    page_hint = models.PositiveIntegerField(null=True, blank=True, help_text="Page of the fixed rendering")

    class Meta:
        ordering = ["run", "order"]
        constraints = [
            models.UniqueConstraint(fields=["run", "order"], name="uniq_block_order"),
            models.UniqueConstraint(
                fields=["run", "block_key"], condition=~models.Q(block_key=""), name="uniq_block_key"
            ),
        ]
