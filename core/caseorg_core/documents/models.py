"""Evidence items, where each copy came from, who may use it, and immutable file versions.

Key rules:
- Blob bytes are content-addressed and never modified or deleted by the app.
- A UseGrant hangs off an Acquisition, never off a Blob, so de-duplicating
  identical bytes can never widen what a proceeding may see.
- Unreviewed cross-use defaults to unavailable: an item is visible in a
  proceeding only through an approved grant for that proceeding.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding


class Blob(models.Model):
    """Immutable bytes in the vault, addressed by SHA-256."""

    sha256 = models.CharField(max_length=64, unique=True)
    size = models.BigIntegerField()
    media_type = models.CharField(max_length=120)
    relative_path = models.CharField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    volume = models.ForeignKey(
        "documents.StorageVolume", null=True, blank=True, on_delete=models.PROTECT, related_name="blobs",
        help_text="Evidence drive holding the bytes; empty = the main vault. Local to this machine.",
    )

    def __str__(self) -> str:
        return f"{self.sha256[:12]} ({self.size} bytes)"

    @property
    def path(self):
        """Where the bytes are right now. Raises ``volumes.VolumeOffline`` when their drive is not connected."""
        if self.volume_id is None:
            return settings.VAULT_DIR / self.relative_path
        from . import volumes

        return volumes.blob_path(self)


class EvidenceItem(models.Model):
    """One logical source (a letter, an email, a photo), however many copies were received."""

    label = models.CharField(max_length=30, unique=True, help_text="Global working label, e.g. EV-0042")
    title = models.CharField(max_length=300)
    is_synthetic = models.BooleanField(default=False, help_text="Invented demo/test data")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # In the Trash: hidden in every case until restored or erased (documents.trash).
    trashed_at = models.DateTimeField(null=True, blank=True)
    trashed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    trash_reason = models.TextField(blank=True, default="")
    # Which numbered kind the item is ("" = evidence, or an area such as "court_documents"); it sets the label's
    # series (documents.numbering). Court documents and correspondence are not evidence.
    area = models.CharField(max_length=30, blank=True, default="")
    # Set on an evidence copy made from a court document or a letter ("Mark as evidence"): where it came from.
    copied_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="evidence_copies"
    )
    copied_from_version = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["label"]

    def __str__(self) -> str:
        return f"{self.label} {self.title}"


class LabelAlias(models.Model):
    """A label an item used to have (e.g. EV-0003 before it became CD-0001): it still finds the item."""

    label = models.CharField(max_length=30, unique=True)
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="label_aliases")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["label"]


class NumberPrefix(models.Model):
    """The prefix of one numbered kind's labels (Settings → Numbering). New numbers only: labels never change."""

    area = models.CharField(max_length=30, unique=True, blank=True)
    prefix = models.CharField(max_length=12)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["area"]


class Acquisition(models.Model):
    """How and from whom one copy was obtained. Grants of permitted use attach here."""

    class Method(models.TextChoices):
        DOCUMENT_DISCLOSURE = "disclosure", "List of documents / disclosure"
        OWN_RECORDS = "own_records", "Own records"
        FILED = "filed", "Filed in court"
        THIRD_PARTY = "third_party", "From a third party"
        PUBLIC = "public", "Public source"
        OTHER = "other", "Other"

    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="acquisitions")
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name="acquisitions")
    original_filename = models.CharField(max_length=255)
    method = models.CharField(max_length=15, choices=Method.choices, default=Method.OTHER)
    received_from = models.CharField(max_length=200, blank=True)
    received_on = models.DateField(null=True, blank=True)
    origin_proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Proceeding in which the copy was produced, if any",
    )
    conditions = models.TextField(blank=True, help_text="Restrictions or undertakings attached to this copy")
    request_id = models.CharField(
        max_length=64, unique=True, help_text="Client idempotency key; a retried upload reuses it"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]


class UseGrant(models.Model):
    """Permission to use one acquisition in one proceeding, for a purpose and audience."""

    class Purpose(models.TextChoices):
        LITIGATION = "litigation", "Preparing this proceeding"
        HEARING = "hearing", "Use at a hearing"

    class Audience(models.TextChoices):
        PRIVATE = "private", "Private work product"
        SHAREABLE = "shareable", "May be shared with the court/parties"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REVOKED = "revoked", "Revoked"

    acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT, related_name="grants")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="grants")
    purpose = models.CharField(max_length=15, choices=Purpose.choices, default=Purpose.LITIGATION)
    audience = models.CharField(max_length=15, choices=Audience.choices, default=Audience.PRIVATE)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    basis = models.TextField(blank=True, help_text="Why this use is permitted")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["acquisition", "proceeding", "purpose", "audience"], name="uniq_grant"
            )
        ]


class UseGrantChange(models.Model):
    """Append-only log of a grant's status changes (revoked, approved again), with the reason. Never edited.

    Changing a grant never deletes anything and never touches the vault: the grant row keeps its current status
    and this log keeps how it got there. The newest row of a grant is its latest change."""

    grant = models.ForeignKey(UseGrant, on_delete=models.PROTECT, related_name="changes")
    from_status = models.CharField(max_length=10, choices=UseGrant.Status.choices, blank=True, default="")
    to_status = models.CharField(max_length=10, choices=UseGrant.Status.choices)
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    changed_at = models.DateTimeField()

    class Meta:
        ordering = ["grant", "changed_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("UseGrantChange rows are append-only; a new change is a new row")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("UseGrantChange rows are append-only; a new change is a new row")


class DocumentVersion(models.Model):
    """An immutable version of an evidence item's file. Citations always pin a version."""

    class Kind(models.TextChoices):
        PDF = "pdf", "PDF"
        DOCX = "docx", "Word document"
        HTML = "html", "HTML"
        XLSX = "xlsx", "Excel workbook"
        CSV = "csv", "CSV"
        MARKDOWN = "markdown", "Markdown"
        IMAGE = "image", "Image"
        EMAIL = "email", "Email message (EML/MSG)"
        MAILBOX = "mailbox", "Mailbox archive (MBOX/Maildir)"
        CHAT = "chat", "Chat export (WhatsApp, SMS, ...)"
        OTHER = "other", "Other"

    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    blob = models.ForeignKey(Blob, on_delete=models.PROTECT, related_name="versions")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    original_name = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["evidence_item", "number"]
        constraints = [
            models.UniqueConstraint(fields=["evidence_item", "number"], name="uniq_version_number")
        ]

    def __str__(self) -> str:
        return f"{self.evidence_item.label} v{self.number}"


class CaseEvidence(models.Model):
    """An evidence item is part of a proceeding's working file."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="evidence")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="cases")
    added_at = models.DateTimeField(auto_now_add=True)
    # Where the item belongs in this case when it is not working evidence: an area the app names
    # (e.g. "court_documents", "correspondence"). Blank means the evidence list.
    placed_in = models.CharField(max_length=30, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "evidence_item"], name="uniq_case_evidence")
        ]


class EvidenceRelationship(models.TextChoices):
    RELATED = "related", "Related"
    SUPPORTS = "supports", "Supports"
    SUPPORTED_BY = "supported_by", "Supported by"
    CONTRADICTS = "contradicts", "Contradicts"
    ATTACHMENT = "attachment", "Attachment of"
    HAS_ATTACHMENT = "has_attachment", "Has attachment"
    DUPLICATE = "duplicate", "Duplicate of"


class EvidenceLink(models.Model):
    """One pair per case. The type reads from first to second, independent of grants or provenance."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="evidence_links")
    first = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="links_as_first")
    second = models.ForeignKey(EvidenceItem, on_delete=models.CASCADE, related_name="links_as_second")
    relationship = models.CharField(
        max_length=20, choices=EvidenceRelationship.choices,
        default=EvidenceRelationship.RELATED, db_default=EvidenceRelationship.RELATED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def inverse(relationship: str) -> str:
        """Read from the opposite endpoint, including when sync swaps local primary keys."""
        kind = EvidenceRelationship
        return {
            kind.SUPPORTS: kind.SUPPORTED_BY,
            kind.SUPPORTED_BY: kind.SUPPORTS,
            kind.ATTACHMENT: kind.HAS_ATTACHMENT,
            kind.HAS_ATTACHMENT: kind.ATTACHMENT,
        }.get(relationship, relationship)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "first", "second"], name="uniq_case_evidence_link"),
            models.CheckConstraint(condition=models.Q(first__lt=models.F("second")), name="evidence_link_ordered"),
            models.CheckConstraint(
                condition=models.Q(relationship__in=EvidenceRelationship.values),
                name="evidence_link_relationship_valid",
            ),
        ]


class FamilyLink(models.Model):
    """One occurrence of a child item inside a container (an email attachment, a nested
    message, a file inside an archive). Shared contract for correspondence and review.

    Every occurrence is its own row, even when the child's bytes are identical to
    another attachment elsewhere: storage deduplicates, provenance does not.
    """

    class Role(models.TextChoices):
        ATTACHMENT = "attachment", "Attachment"
        INLINE = "inline", "Inline part"
        EMBEDDED_MESSAGE = "embedded_message", "Embedded message"
        ARCHIVE_MEMBER = "archive_member", "Archive member"
        REFERENCE = "reference", "Reference / link only"

    parent_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="family_children")
    child_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="family_parents")
    child_version = models.ForeignKey(
        DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="family_parent_links",
        help_text="Null for reference-only occurrences that were not downloaded",
    )
    child_acquisition = models.ForeignKey(
        Acquisition, null=True, blank=True, on_delete=models.PROTECT, related_name="family_links",
        help_text="The acquisition created for this child when it was extracted from the parent",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    locator = models.CharField(max_length=200, help_text="e.g. MIME part path 1.2 or archive member path")
    filename = models.CharField(max_length=255, blank=True)
    occurrence = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["parent_version", "occurrence"]
        constraints = [
            models.UniqueConstraint(fields=["parent_version", "locator"], name="uniq_family_locator"),
        ]


from .volume_models import BlobMove, StorageVolume, VolumeMoveJob  # noqa: E402,F401
from .view_models import SavedEvidenceView  # noqa: E402,F401
