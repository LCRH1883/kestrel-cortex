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

    def __str__(self) -> str:
        return f"{self.sha256[:12]} ({self.size} bytes)"

    @property
    def path(self):
        return settings.VAULT_DIR / self.relative_path


class EvidenceItem(models.Model):
    """One logical source (a letter, an email, a photo), however many copies were received."""

    label = models.CharField(max_length=30, unique=True, help_text="Global working label, e.g. EV-0042")
    title = models.CharField(max_length=300)
    is_synthetic = models.BooleanField(default=False, help_text="Invented demo/test data")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["label"]

    def __str__(self) -> str:
        return f"{self.label} {self.title}"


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


class DocumentVersion(models.Model):
    """An immutable version of an evidence item's file. Citations always pin a version."""

    class Kind(models.TextChoices):
        PDF = "pdf", "PDF"
        DOCX = "docx", "Word document"
        HTML = "html", "HTML"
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

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "evidence_item"], name="uniq_case_evidence")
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
