"""Private working notes and drafts, with immutable revisions and source backlinks.

Rules:
- A WorkingDocument belongs to exactly one proceeding and is private by default.
- Every save creates an immutable WorkingRevision whose exact bytes live in the
  vault (documents.Blob). The document's `head` advances only on a save whose
  expected parent was the head; a stale save is kept as a recoverable branch
  (`conflict_of` set, never the head), so no text is ever silently lost.
- DocumentSourceLink keeps the original quotation from the anchor at insertion
  time, so an edited paragraph can be told apart from the quotation.
- A Word draft (format "docx") stores the exact DOCX bytes per revision; `text`
  is the text python-docx reads from them (for display, search and masking).
- Archiving only hides a document from the notes list (archived_at); it is
  reversible and never touches revisions, links or approvals.
- Derived data carries the scope of its sources: drafts.policy checks
  every linked source at read time; DerivedUseApproval records an express,
  reviewed decision that lets one derivative be used despite a denied source.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Blob, DocumentVersion
from caseorg_core.extraction.models import ExtractionRun


class WorkingDocument(models.Model):
    class Kind(models.TextChoices):
        NOTE = "note", "Note"
        DRAFT = "draft", "Draft"

    class Format(models.TextChoices):
        MARKDOWN = "markdown", "Markdown"
        DOCX = "docx", "Word document"

    class Origin(models.TextChoices):
        BLANK = "blank", "Blank"
        FROM_SOURCE = "from_source", "From source"
        COPY = "copy", "Copy of another note"
        CONVERTED = "converted", "Word copy of a Markdown note"
        CLEAN_COPY = "clean_copy", "Clean copy (changes accepted)"
        IMPORTED = "imported", "Imported Word file"
        BUILT = "built", "Built from the case"

    class Privacy(models.TextChoices):
        PRIVATE = "private", "Private work product"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="working_documents")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.NOTE)
    format = models.CharField(max_length=10, choices=Format.choices, default=Format.MARKDOWN)
    title = models.CharField(max_length=300)
    origin = models.CharField(max_length=15, choices=Origin.choices, default=Origin.BLANK)
    privacy = models.CharField(max_length=10, choices=Privacy.choices, default=Privacy.PRIVATE)
    head = models.ForeignKey(
        "WorkingRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Current revision; only advanced by a save whose parent was the head",
    )
    derived_from = models.ForeignKey(
        "WorkingRevision", null=True, blank=True, on_delete=models.PROTECT, related_name="derivatives",
        help_text="The revision this document was copied, converted or cleaned from",
    )
    derivation = models.JSONField(
        default=dict, blank=True,
        help_text="Recorded choices for a derivative, e.g. {tracked_changes: accepted, comments: removed}",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    noted_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When what the note records took place, if the writer set it; otherwise the note is dated created_at",
    )
    archived_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Set when archived: hidden from the notes list, revisions kept; cleared on restore",
    )
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
    )

    class Meta:
        ordering = ["-updated_at", "-id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} draft {self.id}: {self.title}"


class ImmutableRevision(Exception):
    pass


class WorkingRevision(models.Model):
    """One saved state. Never updated after creation."""

    document = models.ForeignKey(WorkingDocument, on_delete=models.PROTECT, related_name="revisions")
    number = models.PositiveIntegerField()
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=300, help_text="Document title when this revision was saved")
    text = models.TextField(help_text="Decoded copy of the saved bytes, for display and search")
    search_text = models.TextField(help_text="Normalized copy for search")
    idempotency_key = models.CharField(max_length=64)
    conflict_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Set when this save arrived with a stale parent: the head it conflicted with",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["document", "number"]
        constraints = [
            models.UniqueConstraint(fields=["document", "number"], name="uniq_revision_number"),
            models.UniqueConstraint(fields=["document", "idempotency_key"], name="uniq_revision_idempotency"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableRevision("A saved revision is never modified; save a new revision instead")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"draft {self.document_id} rev {self.number}"


class DocumentSourceLink(models.Model):
    """Machine-readable backlink from a section of a revision to its source."""

    revision = models.ForeignKey(WorkingRevision, on_delete=models.PROTECT, related_name="links")
    position = models.PositiveIntegerField(help_text="Order within the revision")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="draft_links",
        help_text="Null for whole-page or whole-document extracts, which cite the version and pages",
    )
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="draft_links")
    run = models.ForeignKey(ExtractionRun, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    page_start = models.PositiveIntegerField(null=True, blank=True)
    page_end = models.PositiveIntegerField(null=True, blank=True)
    origin = models.CharField(max_length=15, blank=True, help_text="embedded / ocr / mixed")
    section_ref = models.CharField(max_length=300, blank=True, help_text="Heading or line range in the text")
    original_quote = models.TextField(help_text="Source text as inserted; compared with the current text")

    class Meta:
        ordering = ["revision", "position"]
        constraints = [
            models.UniqueConstraint(fields=["revision", "position"], name="uniq_link_position"),
        ]


class RevisionRendition(models.Model):
    """A frozen rendering of one exact saved revision (e.g. a PDF for printing). Never updated."""

    class Kind(models.TextChoices):
        PDF = "pdf", "Frozen PDF"

    revision = models.ForeignKey(WorkingRevision, on_delete=models.PROTECT, related_name="renditions")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PDF)
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name="+")
    source_sha256 = models.CharField(max_length=64, help_text="sha256 of the revision bytes that were rendered")
    converter = models.CharField(max_length=120, help_text="Tool and version that produced the rendition")
    page_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "kind"], name="uniq_revision_rendition")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableRevision("A frozen rendition is never modified")
        super().save(*args, **kwargs)


class DerivedUseApproval(models.Model):
    """An express, reviewed decision about one derivative's use despite a denied source.

    Append-only. The newest row for (document, proceeding, destination) is in force:
    ``approve`` permits the revision named here and later revisions of the same
    document, but only for the source versions listed in ``waived_versions`` (the
    ones denied when the decision was recorded). A source that becomes denied
    later blocks the draft again. ``withdraw`` ends an earlier approval. A sealed
    source can never be waived.
    """

    class Action(models.TextChoices):
        APPROVE = "approve", "Approve derived use"
        WITHDRAW = "withdraw", "Withdraw approval"

    document = models.ForeignKey(WorkingDocument, on_delete=models.PROTECT, related_name="use_approvals")
    revision = models.ForeignKey(WorkingRevision, on_delete=models.PROTECT, related_name="+")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="+")
    destination = models.CharField(max_length=20)
    action = models.CharField(max_length=10, choices=Action.choices, default=Action.APPROVE)
    waived_versions = models.JSONField(default=list, help_text="DocumentVersion ids this decision covers")
    reason = models.TextField()
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("DerivedUseApproval rows are append-only; record a new row instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("DerivedUseApproval rows are append-only; record a withdrawal instead")


class NoteBlockLink(models.Model):
    """Links a specific block/excerpt in a WorkingDocument to a target in the same proceeding."""

    class TargetKind(models.TextChoices):
        CLAIM = "claim", "Claim"
        EVIDENCE = "evidence", "Evidence"
        CORRESPONDENCE = "correspondence", "Correspondence"
        AUTHORITY = "authority", "Authority"
        CHRONOLOGY = "chronology", "Chronology"

    document = models.ForeignKey(WorkingDocument, on_delete=models.CASCADE, related_name="block_links")
    block_excerpt = models.CharField(max_length=300)
    target_kind = models.CharField(max_length=20, choices=TargetKind.choices)
    target_ref = models.CharField(max_length=120)
    target_label = models.CharField(max_length=250)
    target_url = models.CharField(max_length=300)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["target_kind", "target_ref"], name="drafts_blocklink_target_idx"),
        ]

    def __str__(self) -> str:
        return f"draft {self.document_id} -> {self.target_kind}:{self.target_ref}"

