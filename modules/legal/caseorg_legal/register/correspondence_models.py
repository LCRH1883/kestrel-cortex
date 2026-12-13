"""Case correspondence entries (letters, emails, drafts, signed copies) and reusable letter templates.

Design invariants:
- Correspondence is distinct from court filings: most items are organizing
  communications between parties, counsel, witnesses, experts, or third parties,
  while selected items (or their attachments) may be tagged or promoted into the
  write-once Evidence vault.
- Every read of a linked EvidenceItem / DocumentVersion goes through
  ``caseorg_core.documents.scope``.
- Drafts and signed copies are tracked as explicit versions on one
  ``CorrespondenceEntry`` so Draft v1 and Signed v2 stay connected.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Party, PartyGroup, Proceeding
from caseorg_core.documents.models import DocumentVersion, EvidenceItem


class CorrespondenceClassification(models.TextChoices):
    NONE = "none", "Organizing (general)"
    EVIDENCE = "evidence", "Evidence"
    PRIVILEGED = "privileged", "Privileged"
    WITHOUT_PREJUDICE = "without_prejudice", "Without prejudice / Settlement"
    CONFIDENTIAL = "confidential", "Confidential"
    OTHER = "other", "Other"


class DeliveryMethod(models.TextChoices):
    LETTER = "letter", "Letter / mail"
    EMAIL = "email", "Email"
    REGISTERED_MAIL = "registered_mail", "Registered mail"
    COURIER = "courier", "Courier"
    FAX = "fax", "Fax"
    HAND = "hand", "Hand delivery"
    PORTAL = "portal", "Online portal"
    OTHER = "other", "Other"


class LetterTemplate(models.Model):
    """Reusable letter template, scoped workspace-wide, to one case, or to a specific person/party/group."""

    class Audience(models.TextChoices):
        OPPOSING_COUNSEL = "opposing_counsel", "Opposing counsel"
        OPPOSING_PARTY = "opposing_party", "Opposing party / group"
        WITNESS = "witness", "Witness"
        EXPERT = "expert", "Expert"
        THIRD_PARTY = "third_party", "Third party"
        CUSTODIAN = "custodian", "Records custodian"
        CLIENT = "client", "Client / co-party"
        COURT_REGISTRY = "court_registry", "Court registry"
        GENERAL = "general", "General"

    proceeding = models.ForeignKey(
        Proceeding,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="letter_templates",
        help_text="Null for workspace-wide templates reusable across cases",
    )
    code = models.SlugField(max_length=80, blank=True, default="", db_default="")
    name = models.CharField(max_length=200)
    audience = models.CharField(
        max_length=24, choices=Audience.choices, default=Audience.GENERAL
    )
    target_party = models.ForeignKey(
        Party,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="letter_templates",
        help_text="Optional specific person or organization this template is tailored for",
    )
    target_group = models.ForeignKey(
        PartyGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="letter_templates",
        help_text="Optional party group (e.g. Defendants, Plaintiffs) this template is tailored for",
    )
    default_classification = models.CharField(
        max_length=24,
        choices=CorrespondenceClassification.choices,
        default=CorrespondenceClassification.NONE,
    )
    default_classification_label = models.CharField(max_length=80, blank=True, default="", db_default="")
    default_delivery_method = models.CharField(
        max_length=20,
        choices=DeliveryMethod.choices,
        default=DeliveryMethod.LETTER,
    )
    subject_template = models.CharField(max_length=300, blank=True)
    body_template = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_system = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["is_system", "audience", "name", "id"]

    def __str__(self) -> str:
        return self.name


class CorrespondenceEntry(models.Model):
    """One logical letter, email, or communication in a case with From -> To, classification, and versions."""

    class Channel(models.TextChoices):
        LETTER = "letter", "Letter"
        EMAIL = "email", "Email"
        FAX = "fax", "Fax"
        MEMO = "memo", "Note / memo"
        OTHER = "other", "Other"

    class Direction(models.TextChoices):
        OUTGOING = "outgoing", "Sent by us"
        INCOMING = "incoming", "Received by us"
        THIRD_PARTY = "third_party", "Between other parties"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        READY_FOR_SIGNATURE = "ready_for_signature", "Ready for signature"
        SIGNED = "signed", "Signed"
        SENT = "sent", "Sent"
        RECEIVED = "received", "Received"
        SUPERSEDED = "superseded", "Superseded"

    proceeding = models.ForeignKey(
        Proceeding, on_delete=models.PROTECT, related_name="correspondence_entries"
    )
    channel = models.CharField(max_length=12, choices=Channel.choices, default=Channel.LETTER)
    direction = models.CharField(
        max_length=15, choices=Direction.choices, default=Direction.OUTGOING
    )
    subject = models.CharField(max_length=300)
    delivery_method = models.CharField(
        max_length=20, choices=DeliveryMethod.choices, default=DeliveryMethod.LETTER
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    classification = models.CharField(
        max_length=24,
        choices=CorrespondenceClassification.choices,
        default=CorrespondenceClassification.NONE,
    )
    classification_label = models.CharField(max_length=80, blank=True, default="", db_default="")
    # Structured sender/recipient lists: [{kind, id, name, role_label, email, address}]
    from_entries = models.JSONField(default=list, blank=True)
    to_entries = models.JSONField(default=list, blank=True)
    cc_entries = models.JSONField(default=list, blank=True)
    correspondence_date = models.DateField(null=True, blank=True)
    signed_on = models.DateField(null=True, blank=True)
    sent_on = models.DateField(null=True, blank=True)
    template = models.ForeignKey(
        LetterTemplate,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entries",
    )
    body_text = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    source_email = models.ForeignKey(
        EvidenceItem,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="correspondence_entries",
        help_text="Imported email item linked as correspondence",
    )
    promoted_evidence = models.ForeignKey(
        EvidenceItem,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="promoted_from_correspondence",
        help_text="Evidence item created or linked when brought into Evidence",
    )
    in_evidence = models.BooleanField(
        default=False,
        help_text="True once explicitly tagged/brought into the Evidence vault",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [models.F("correspondence_date").desc(nulls_last=True), "-updated_at", "-id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.subject}"


class CorrespondenceEntryVersion(models.Model):
    """Draft, signed copy, sent copy, or received original for one CorrespondenceEntry."""

    class Stage(models.TextChoices):
        DRAFT = "draft", "Draft"
        FOR_SIGNATURE = "for_signature", "For signature"
        SIGNED = "signed", "Signed copy"
        SENT_COPY = "sent_copy", "Sent copy"
        RECEIVED_COPY = "received_copy", "Received copy"
        OTHER = "other", "Other copy"

    entry = models.ForeignKey(
        CorrespondenceEntry, on_delete=models.CASCADE, related_name="versions"
    )
    version_number = models.PositiveIntegerField()
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.DRAFT)
    document_version = models.ForeignKey(
        DocumentVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="correspondence_entry_versions",
        help_text="Vault file for a signed scan, uploaded letter, or exported DOCX",
    )
    body_snapshot = models.TextField(blank=True)
    dated_on = models.DateField(null=True, blank=True)
    summary = models.CharField(max_length=300, blank=True)
    is_current = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["entry", "version_number", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["entry", "version_number"], name="uniq_correspondence_entry_version"
            )
        ]

    def __str__(self) -> str:
        return f"{self.entry.subject} v{self.version_number} ({self.get_stage_display()})"
