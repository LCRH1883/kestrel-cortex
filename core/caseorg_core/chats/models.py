"""Chat exports (WhatsApp, SMS, Teams, KakaoTalk ...) held as evidence.

Three layers:

1. The original export file is an ordinary evidence item: Blob (write-once) + DocumentVersion
   (kind ``chat``) + Acquisition. Nothing here ever changes those bytes.
2. Each parse is one extraction.ExtractionRun. It produces one SourceBlock per message (so search,
   anchors and comments work unchanged) and one ChatMessage row with the structured facts. Every
   message keeps its line and byte range in the original and the timestamp text as written.
   Runs are never edited: changing settings makes a new generation; older ones stay for anchors.
3. The user's own work (participant mapping now; tags, translations, comparisons later) points at
   these rows and never rewrites them.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock


class Platform(models.TextChoices):
    WHATSAPP = "whatsapp", "WhatsApp"
    SMS = "sms", "SMS"
    TEAMS = "teams", "Microsoft Teams"
    KAKAO = "kakao", "KakaoTalk"
    OTHER = "other", "Other"


class DateOrder(models.TextChoices):
    AUTO = "", "Detect"
    YMD = "ymd", "Year-month-day"
    DMY = "dmy", "Day-month-year"
    MDY = "mdy", "Month-day-year"


class ChatSource(models.Model):
    """One imported chat export and the settings the next parse will use (mutable)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting to be read"
        READY = "ready", "Ready"
        NEEDS_REVIEW = "needs_review", "Needs review"
        FAILED = "failed", "Failed"

    version = models.OneToOneField(DocumentVersion, on_delete=models.PROTECT, related_name="chat_source")
    platform = models.CharField(max_length=10, choices=Platform.choices, default=Platform.OTHER)
    title = models.CharField(max_length=300, blank=True)
    profile_key = models.CharField(max_length=60, blank=True, help_text="Format profile; blank = detect")
    timezone = models.CharField(max_length=64, default="UTC", help_text="IANA zone of the exporting device")
    timezone_confirmed = models.BooleanField(default=False)
    date_order = models.CharField(max_length=3, choices=DateOrder.choices, blank=True)
    self_name = models.CharField(max_length=200, blank=True, help_text="Sender name that means the owner")
    member_name = models.TextField(blank=True, help_text="Chat file inside a zip export (zip paths can be long)")
    current_run = models.ForeignKey(
        ExtractionRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="Newest finished parse",
    )
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PENDING)
    message_count = models.PositiveIntegerField(default=0)
    coverage_start = models.DateTimeField(null=True, blank=True)
    coverage_end = models.DateTimeField(null=True, blank=True)
    warnings = models.JSONField(default=list, blank=True, help_text="[{code, message, count?}] from the newest parse")
    stats = models.JSONField(default=dict, blank=True)
    clock_offset_seconds = models.IntegerField(
        default=0, help_text="Added to every sent_at to correct the device clock; each change is in ClockCorrection",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "id"]

    def __str__(self):
        return f"{self.get_platform_display()}: {self.title or self.version_id}"


class ChatParseSettings(models.Model):
    """Exactly what one parse used: profile spec, timezone, date order, owner. Never edited."""

    run = models.OneToOneField(ExtractionRun, on_delete=models.CASCADE, related_name="chat_settings")
    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="parses")
    parser_version = models.CharField(max_length=40)
    profile_key = models.CharField(max_length=60)
    profile_spec = models.JSONField(default=dict)
    spec_sha256 = models.CharField(max_length=64)
    timezone = models.CharField(max_length=64)
    date_order = models.CharField(max_length=3)
    self_name = models.CharField(max_length=200, blank=True)
    member_name = models.TextField(blank=True)
    member_sha256 = models.CharField(max_length=64, blank=True)
    encoding = models.CharField(max_length=20, blank=True)
    settings_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class ChatParticipant(models.Model):
    """A sender exactly as one parse found it."""

    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="chat_participants")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    is_self = models.BooleanField(default=False)
    message_count = models.PositiveIntegerField(default=0)
    first_at = models.DateTimeField(null=True, blank=True)
    last_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["run", "-message_count", "name"]
        constraints = [models.UniqueConstraint(fields=["run", "name", "phone"], name="uniq_chat_participant")]


class ParticipantMapping(models.Model):
    """The user's link from an export name (and number) to a person. Survives re-parses."""

    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="mappings")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="chat_mappings")
    display_name = models.CharField(max_length=200, blank=True)
    note = models.CharField(max_length=300, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source", "name"]
        constraints = [models.UniqueConstraint(fields=["source", "name", "phone"], name="uniq_chat_mapping")]


class ChatMessage(models.Model):
    """One message in one parse generation. Derived; rebuilt only by a new generation."""

    class Kind(models.TextChoices):
        TEXT = "text", "Text"
        MEDIA = "media", "Attachment"
        MEDIA_MISSING = "media_missing", "Media not included"
        SYSTEM = "system", "System"
        DELETED = "deleted", "Deleted"
        CALL = "call", "Call"
        LOCATION = "location", "Location"
        POLL = "poll", "Poll"
        CONTACT = "contact", "Contact card"

    class Direction(models.TextChoices):
        UNKNOWN = "", "Unknown"
        SENT = "sent", "Sent by owner"
        RECEIVED = "received", "Received by owner"

    class Precision(models.TextChoices):
        SECOND = "second", "To the second"
        MINUTE = "minute", "To the minute"

    class TzStatus(models.TextChoices):
        OK = "ok", "Normal"
        AMBIGUOUS = "ambiguous", "Clock went back (two possible times)"
        NONEXISTENT = "nonexistent", "Clock went forward (time did not exist)"
        UNPARSED = "unparsed", "Timestamp could not be read"

    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="chat_messages")
    block = models.OneToOneField(SourceBlock, on_delete=models.CASCADE, related_name="chat_message")
    seq = models.PositiveIntegerField(help_text="1-based order in the export")
    sent_at = models.DateTimeField(null=True, blank=True, help_text="UTC")
    sent_local = models.CharField(max_length=19, blank=True, help_text="Device-local time as parsed, ISO")
    sent_raw = models.CharField(max_length=120, blank=True, help_text="Timestamp text exactly as written")
    precision = models.CharField(max_length=6, choices=Precision.choices, default=Precision.MINUTE)
    tz_status = models.CharField(max_length=11, choices=TzStatus.choices, default=TzStatus.OK)
    sender = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    participant = models.ForeignKey(
        ChatParticipant, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages"
    )
    direction = models.CharField(max_length=8, choices=Direction.choices, blank=True)
    kind = models.CharField(max_length=14, choices=Kind.choices, default=Kind.TEXT)
    body_text = models.TextField(blank=True)
    edited = models.BooleanField(default=False)
    media_refs = models.JSONField(default=list, blank=True, help_text="[{name, present}] attachments named")
    line_start = models.PositiveIntegerField(help_text="1-based first line in the original")
    line_end = models.PositiveIntegerField(help_text="1-based last line in the original")
    byte_start = models.PositiveBigIntegerField(help_text="Offset of the first byte in the original chat file")
    byte_end = models.PositiveBigIntegerField(help_text="Offset after the last byte (half-open)")
    raw_sha256 = models.CharField(max_length=64, help_text="sha256 of the original bytes of this message")

    class Meta:
        ordering = ["run", "seq"]
        constraints = [models.UniqueConstraint(fields=["run", "seq"], name="uniq_chat_message_seq")]
        indexes = [
            models.Index(fields=["run", "sent_at", "seq"], name="chat_msg_time"),
            models.Index(fields=["run", "sender"], name="chat_msg_sender"),
        ]


class ClockCorrection(models.Model):
    """One change of a chat's clock offset and why. Append-only: the log is never edited."""

    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="clock_corrections")
    offset_seconds = models.IntegerField()
    previous_offset_seconds = models.IntegerField()
    reason = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ClockCorrection rows are append-only; record a new correction instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("ClockCorrection rows are append-only; record a new correction instead")


class ChatTimelineView(models.Model):
    """A saved side-by-side timeline: which chats (by evidence label, in column order) and how rows group."""

    class Grouping(models.TextChoices):
        MINUTE = "minute", "Same minute"
        STRICT = "strict", "One message per row"
        HOUR = "hour", "Same hour"
        DAY = "day", "Same day"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="chat_timeline_views")
    title = models.CharField(max_length=200)
    columns = models.JSONField(default=list, help_text="Evidence labels in column order")
    grouping = models.CharField(max_length=6, choices=Grouping.choices, default=Grouping.MINUTE)
    gap_minutes = models.PositiveIntegerField(default=360)
    display_tz = models.CharField(max_length=64, blank=True, help_text="IANA zone; blank = the viewer's browser")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "id"]
