"""Correspondence records layered on the shared evidence model.

There is no second evidence database: every message, attachment and archive is
an ordinary documents.EvidenceItem with its own Acquisition and DocumentVersion.
The rows here describe what was parsed out of those immutable originals:
headers, participants, the MIME tree, thread relationships and where in an
archive a message came from. Attachment occurrences are documents.FamilyLink.

Parsed data can be rebuilt from the vault bytes. User classifications are
stored separately and never rewrite an original.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from caseorg_core.cases.models import Party
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem


class Correspondence(models.Model):
    """A communication (email, letter, chat message, fax) held as one evidence item."""

    class Type(models.TextChoices):
        EMAIL = "email", "Email"
        LETTER = "letter", "Letter"
        CHAT = "chat", "Chat message"
        FAX = "fax", "Fax"
        OTHER = "other", "Other"

    class Precision(models.TextChoices):
        SECOND = "second", "To the second"
        MINUTE = "minute", "To the minute"
        DAY = "day", "Day only"
        UNKNOWN = "unknown", "Unknown / not stated"

    class Direction(models.TextChoices):
        INCOMING = "incoming", "Received by custodian"
        OUTGOING = "outgoing", "Sent by custodian"
        INTERNAL = "internal", "Custodian on both sides"

    evidence_item = models.OneToOneField(EvidenceItem, on_delete=models.PROTECT, related_name="correspondence")
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.EMAIL)
    subject = models.CharField(max_length=500, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True, help_text="Sender-reported time (Date header), in UTC")
    sent_at_reported = models.CharField(
        max_length=40, blank=True, help_text="Sender-reported time as ISO 8601 with its original offset"
    )
    sent_at_raw = models.CharField(max_length=300, blank=True, help_text="Date header exactly as received")
    date_precision = models.CharField(max_length=10, choices=Precision.choices, default=Precision.UNKNOWN)
    tz_offset_minutes = models.IntegerField(null=True, blank=True, help_text="Null when the offset was -0000/absent")
    received_at = models.DateTimeField(
        null=True, blank=True, help_text="Server-reported time from the topmost Received header, when present"
    )
    direction = models.CharField(max_length=10, choices=Direction.choices, blank=True)
    custodian = models.CharField(max_length=200, blank=True, help_text="Whose mailbox or file this copy came from")
    in_evidence = models.BooleanField(
        default=False,
        help_text="Whether this email has been tagged/moved into Evidence (separate from Correspondence).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sent_at", "id"]


class Conversation(models.Model):
    """A logical grouping of messages joined by header evidence.

    Deliberately has no stored title: the title shown to a proceeding is taken
    from the earliest message visible there, so a hidden message's subject
    never leaks through the thread.
    """

    created_at = models.DateTimeField(auto_now_add=True)


class EmailMessage(models.Model):
    """Parsed header and structure facts for one stored email version."""

    class ParseStatus(models.TextChoices):
        PARSED = "parsed", "Parsed"
        PARTIAL = "partial", "Parsed with problems"
        BLOCKED = "blocked", "Stored; content blocked (encrypted)"
        UNSUPPORTED = "unsupported", "Stored; format not parsed yet"
        FAILED = "failed", "Stored; parsing failed"

    correspondence = models.OneToOneField(Correspondence, on_delete=models.PROTECT, related_name="email")
    native_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="+")
    message_id_raw = models.CharField(max_length=1000, null=True, blank=True)
    message_id = models.CharField(max_length=1000, blank=True, db_index=True, help_text="Normalized; advisory only")
    in_reply_to = models.CharField(max_length=1000, blank=True, help_text="Normalized first In-Reply-To id")
    references = models.JSONField(default=list, help_text="Normalized References ids, oldest first")
    raw_header_block = models.TextField(blank=True)
    headers = models.JSONField(default=list, help_text="[[name, raw value], ...] in original order, repeats kept")
    defects = models.JSONField(default=list, help_text="[{path, defect, detail}]")
    parser_version = models.CharField(max_length=60)
    parse_status = models.CharField(max_length=12, choices=ParseStatus.choices, default=ParseStatus.PARSED)
    parse_message = models.CharField(max_length=300, blank=True, help_text="Operational message; never body text")
    conversation = models.ForeignKey(
        Conversation, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages"
    )
    created_at = models.DateTimeField(auto_now_add=True)


class CorrespondenceParticipant(models.Model):
    class Role(models.TextChoices):
        FROM = "from", "From"
        SENDER = "sender", "Sender"
        TO = "to", "To"
        CC = "cc", "Cc"
        BCC = "bcc", "Bcc"
        REPLY_TO = "reply_to", "Reply-To"

    correspondence = models.ForeignKey(Correspondence, on_delete=models.CASCADE, related_name="participants")
    role = models.CharField(max_length=10, choices=Role.choices)
    position = models.PositiveSmallIntegerField(default=0)
    display_name = models.CharField(max_length=300, blank=True)
    address = models.CharField(max_length=320, blank=True)
    party = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="Suggested match by name or address; not verified identity",
    )
    party_verified = models.BooleanField(default=False)

    class Meta:
        ordering = ["correspondence", "role", "position"]


class MimePart(models.Model):
    class Role(models.TextChoices):
        BODY_TEXT = "body_text", "Plain-text body"
        BODY_HTML = "body_html", "HTML body"
        ATTACHMENT = "attachment", "Attachment"
        INLINE = "inline", "Inline part"
        EMBEDDED_MESSAGE = "embedded_message", "Attached message"
        OTHER = "other", "Container / other"

    message = models.ForeignKey(EmailMessage, on_delete=models.CASCADE, related_name="parts")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    path = models.CharField(max_length=100, help_text="IMAP-style part number; 0 is a multipart root")
    order = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=200, help_text="As declared")
    content_type_detected = models.CharField(max_length=200, blank=True)
    disposition = models.CharField(max_length=30, blank=True)
    filename_raw = models.CharField(max_length=500, blank=True, help_text="Filename exactly as declared")
    filename = models.CharField(max_length=255, blank=True, help_text="Sanitized name used for storage")
    content_id = models.CharField(max_length=500, blank=True)
    charset = models.CharField(max_length=60, blank=True)
    transfer_encoding = models.CharField(max_length=40, blank=True)
    size = models.BigIntegerField(null=True, blank=True, help_text="Decoded size")
    sha256 = models.CharField(max_length=64, blank=True, help_text="Digest of decoded bytes")
    role = models.CharField(max_length=20, choices=Role.choices)
    child_item = models.ForeignKey(
        EvidenceItem, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Evidence item created for this attachment / inline / attached message",
    )
    extraction_status = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["message", "order"]
        constraints = [models.UniqueConstraint(fields=["message", "path"], name="uniq_mime_path")]


class AttachmentLetterChoice(models.Model):
    """Case-specific override of filename recognition for one attachment occurrence."""

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE)
    part = models.ForeignKey(MimePart, on_delete=models.CASCADE)
    is_letter = models.BooleanField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "part"], name="unique_case_attachment_letter_choice"),
        ]


class ConversationLink(models.Model):
    """Source message → target message, or → a placeholder for a message we do not have."""

    class Type(models.TextChoices):
        REPLY = "reply", "Reply to"
        FORWARD = "forward", "Forward of"
        RELATED = "related", "Related"

    class Basis(models.TextChoices):
        HEADER = "header", "Message headers"
        PROVIDER = "provider", "Provider thread id"
        HEURISTIC = "heuristic", "Subject/participant heuristic (proposal)"

    source = models.ForeignKey(EmailMessage, on_delete=models.CASCADE, related_name="links_out")
    target = models.ForeignKey(
        EmailMessage, null=True, blank=True, on_delete=models.SET_NULL, related_name="links_in"
    )
    target_reference = models.CharField(
        max_length=1000, blank=True, help_text="The normalized Message-ID the link rests on (placeholder if no target)"
    )
    type = models.CharField(max_length=10, choices=Type.choices)
    basis = models.CharField(max_length=10, choices=Basis.choices)
    confidence = models.FloatField(default=1.0)
    confirmed = models.BooleanField(default=False, help_text="A person confirmed this link")
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["source", "id"]
        constraints = [
            models.CheckConstraint(condition=~Q(target=F("source")), name="no_self_conversation_link"),
        ]


class SourceMessageOccurrence(models.Model):
    """Where one acquired copy of a message came from (file, archive member, attached message)."""

    class Derivation(models.TextChoices):
        NATIVE = "native", "Native file as received"
        ARCHIVE_MEMBER = "archive_member", "Extracted from a mailbox archive"
        RECONSTRUCTED = "reconstructed", "Reconstructed from parent MIME"

    acquisition = models.OneToOneField(Acquisition, on_delete=models.PROTECT, related_name="message_occurrence")
    archive_acquisition = models.ForeignKey(
        Acquisition, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The archive or parent message acquisition this copy was extracted from",
    )
    archive_locator = models.CharField(max_length=200, blank=True, help_text="e.g. mbox:index=3;offset=1024")
    retrieval_method = models.CharField(max_length=30, default="file_import")
    native = models.BooleanField(default=True)
    derivation = models.CharField(max_length=20, choices=Derivation.choices, default=Derivation.NATIVE)
    batch_request_id = models.CharField(max_length=64, blank=True)
    parser_warnings = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)


class MailAccount(models.Model):
    """Read-only mail account connection metadata.

    IMAP passwords and legacy Graph tokens are referenced by environment variable.
    Graph client secrets and tokens are encrypted and stay on this server.
    """

    class Kind(models.TextChoices):
        IMAP = "imap", "IMAP (including Gmail)"
        MICROSOFT_GRAPH = "microsoft_graph", "Microsoft Graph (read-only)"

    class TagMatchMode(models.TextChoices):
        ANY = "any", "Match any tag"
        ALL = "all", "Match all tags"

    # Retained for callers of the older case-specific import endpoints.
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    host = models.CharField(max_length=255, blank=True, help_text="e.g. imap.gmail.com or graph.microsoft.com")
    port = models.PositiveIntegerField(default=993)
    use_tls = models.BooleanField(default=True)
    username = models.CharField(max_length=320, blank=True, help_text="Email address or account login")
    secret_env_var = models.CharField(
        max_length=120, blank=True,
        help_text="Environment variable name holding app password or legacy Graph bearer token",
    )
    graph_tokens = models.TextField(blank=True)
    graph_client_secret = models.TextField(blank=True)
    graph_identity = models.CharField(max_length=120, blank=True)
    auto_sync = models.BooleanField(default=False)
    tenant_id = models.CharField(max_length=120, blank=True, help_text="Microsoft Entra tenant ID (Graph)")
    client_id = models.CharField(max_length=120, blank=True, help_text="Microsoft Entra app client ID (Graph)")
    default_folder = models.CharField(max_length=200, default="INBOX")
    shared_mailbox = models.CharField(
        max_length=320,
        blank=True,
        default="",
        help_text="Shared mailbox email/UPN (Microsoft Graph) or shared folder prefix (IMAP)",
    )
    allowed_folders = models.JSONField(
        default=list,
        blank=True,
        help_text="Selected folder names/IDs. Graph requires an explicit selection.",
    )
    folder_paths = models.JSONField(default=dict, blank=True, help_text="Last known Outlook paths by archive folder key.")
    sent_folders = models.JSONField(
        default=list,
        blank=True,
        help_text="Selected folders holding mail the mailbox owner sent (e.g. Sent Items). Their mail is recorded as sent.",
    )
    required_tags = models.JSONField(
        default=list,
        blank=True,
        help_text="Optional list of required mail tags (Graph categories or IMAP keywords/labels)",
    )
    tag_match_mode = models.CharField(
        max_length=10,
        choices=TagMatchMode.choices,
        default=TagMatchMode.ANY,
    )
    auto_apply_tags = models.BooleanField(
        default=True,
        help_text="Apply matched mail tags as item tags upon import",
    )
    custodian = models.CharField(max_length=200, blank=True)
    enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"


class MailSyncState(models.Model):
    """Per-folder sync cursor and UIDVALIDITY / delta tracking for a MailAccount."""

    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="sync_states")
    folder = models.CharField(max_length=200)
    uidvalidity = models.BigIntegerField(null=True, blank=True, help_text="IMAP folder UIDVALIDITY")
    last_uid = models.BigIntegerField(default=0)
    delta_link = models.TextField(blank=True, help_text="Microsoft Graph delta/pagination link")
    graph_since = models.DateField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["account", "folder"]
        constraints = [
            models.UniqueConstraint(fields=["account", "folder"], name="uniq_mail_sync_account_folder"),
        ]


class MailSyncRun(models.Model):
    """Latest user-requested Outlook sync. Folder cursors and the archive outlive each run."""

    class Status(models.TextChoices):
        RUNNING = "running", "Syncing"
        COMPLETE = "complete", "Complete"
        FAILED = "failed", "Failed"

    account = models.OneToOneField(MailAccount, on_delete=models.CASCADE, related_name="manual_sync_run")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    folders = models.JSONField(default=list)
    mailbox = models.CharField(max_length=320, blank=True)
    since = models.DateField(null=True, blank=True)
    folder_index = models.PositiveIntegerField(default=0)
    step = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    filtered_out_count = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)


class MailArchivedMessage(models.Model):
    """Durable archive-only ledger of messages already fetched from a MailAccount.

    Intentionally holds no foreign key to EvidenceItem or Acquisition: if an
    imported email is later deleted or removed in the app, this tombstone stays
    so the connector never refetches it from the mail server (and never deletes
    anything on the server).
    """

    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="archived_messages")
    folder = models.CharField(max_length=200)
    uidvalidity = models.BigIntegerField(null=True, blank=True)
    remote_id = models.CharField(max_length=500)
    request_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    message_id_header = models.CharField(max_length=1000, blank=True, default="", db_index=True)
    evidence_label = models.CharField(max_length=40, blank=True, default="")
    archived_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-archived_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "folder", "remote_id"],
                name="uniq_mail_archived_account_folder_remote",
            ),
        ]


class InboxColumnPreferences(models.Model):
    """Private inbox layout on this installation."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    widths = models.JSONField(default=dict, blank=True)


class CorrespondenceReceiptSettings(models.Model):
    """Deemed receipt / service cutoff rule (e.g. after 4:00 PM or on a weekend -> next weekday)."""

    enabled = models.BooleanField(default=True)
    cutoff_time = models.CharField(
        max_length=5,
        default="16:00",
        help_text="24-hour HH:MM local cutoff time; messages at or after this time count as received the next weekday",
    )
    timezone = models.CharField(
        max_length=64,
        default="America/Vancouver",
        help_text="IANA timezone name used to evaluate the cutoff (e.g. America/Vancouver, America/Toronto)",
    )
    roll_weekends = models.BooleanField(
        default=True,
        help_text="When true, messages received on Saturday or Sunday count as received on Monday",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "correspondence receipt settings"
        verbose_name_plural = "correspondence receipt settings"

    @classmethod
    def current(cls) -> "CorrespondenceReceiptSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class AttachmentReceiptCorrection(models.Model):
    """One reviewed correction to a receipt's attachment association."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="+")
    parent_acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT, related_name="+")
    parent_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="+")

    child_acquisition = models.ForeignKey(Acquisition, on_delete=models.PROTECT, related_name="+")
    child_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="+")
    locator = models.CharField(max_length=200)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    sources = models.JSONField()
    supersedes = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by",
    )

    class Meta:
        indexes = [
            models.Index(fields=["proceeding", "parent_acquisition", "locator"], name="attachment_receipt_lookup"),
        ]

    @property
    def association(self):
        return self.parent_version_id, self.child_acquisition_id, self.child_version_id
