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


class ChatFormatProfile(models.Model):
    """Your copy of a format profile. Built-in profiles live in parsers/profiles.py and are read-only;
    duplicating one makes a row here. Its rules are in versions; ``ChatSource.profile_key`` names it as
    ``custom-<id>`` and a parse uses its newest version at that moment."""

    label = models.CharField(max_length=120)
    platform = models.CharField(max_length=10, choices=Platform.choices, default=Platform.OTHER)
    derived_from = models.CharField(max_length=60, blank=True, help_text="Key of the profile it was copied from")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["label", "id"]

    @property
    def key(self) -> str:
        return f"custom-{self.id}"

    def __str__(self):
        return self.label


class ChatFormatProfileVersion(models.Model):
    """One frozen set of rules. Never edited: every save makes a new version, so each parse records
    exactly which rules produced it (ChatParseSettings.profile_version)."""

    profile = models.ForeignKey(ChatFormatProfile, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    spec = models.JSONField()
    spec_sha256 = models.CharField(max_length=64)
    note = models.CharField(max_length=300, blank=True)
    origin = models.CharField(max_length=10, default="manual", help_text="manual, or ai when an AI proposed it")
    ai_run_id = models.CharField(max_length=36, blank=True, help_text="ChatAssistRun.run_id of the proposal")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["profile", "number"]
        constraints = [models.UniqueConstraint(fields=["profile", "number"], name="uniq_chat_profile_version")]


class ChatParseSettings(models.Model):
    """Exactly what one parse used: profile spec, timezone, date order, owner. Never edited."""

    run = models.OneToOneField(ExtractionRun, on_delete=models.CASCADE, related_name="chat_settings")
    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="parses")
    parser_version = models.CharField(max_length=40)
    profile_key = models.CharField(max_length=60)
    profile_spec = models.JSONField(default=dict)
    spec_sha256 = models.CharField(max_length=64)
    profile_version = models.ForeignKey(
        ChatFormatProfileVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="parses",
        help_text="Your profile version used; null for a built-in profile",
    )
    timezone = models.CharField(max_length=64)
    date_order = models.CharField(max_length=3)
    self_name = models.CharField(max_length=200, blank=True)
    member_name = models.TextField(blank=True)
    member_sha256 = models.CharField(max_length=64, blank=True)
    encoding = models.CharField(max_length=20, blank=True)
    settings_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def reading_timezone(self) -> str:
        """Older Teams readings recorded the import form zone despite parsing UTC records."""
        return "UTC" if self.profile_spec.get("utc_times") else self.timezone


class ChatParticipant(models.Model):
    """A sender exactly as one parse found it."""

    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="chat_participants")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    handle = models.CharField(max_length=320, blank=True,
                              help_text="Account identity when the export gives one (Teams: email, else Entra ID)")
    is_self = models.BooleanField(default=False)
    message_count = models.PositiveIntegerField(default=0)
    first_at = models.DateTimeField(null=True, blank=True)
    last_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["run", "-message_count", "name"]
        constraints = [models.UniqueConstraint(fields=["run", "name", "phone"], name="uniq_chat_participant")]


class ParticipantMapping(models.Model):
    """The user's link from an export name (and number) to a person. Survives re-parses.

    ``handle`` is the sender's account identity when it was known at saving; the mapping then also applies to
    any other name that account uses, here and in the other chats visible in the same proceeding."""

    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="mappings")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    handle = models.CharField(max_length=320, blank=True)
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
    external_id = models.CharField(max_length=200, blank=True, help_text="The app's own message id (Teams)")
    reply_to_seq = models.PositiveIntegerField(null=True, blank=True, help_text="seq of the message replied to")

    class Meta:
        ordering = ["run", "seq"]
        constraints = [models.UniqueConstraint(fields=["run", "seq"], name="uniq_chat_message_seq")]
        indexes = [
            models.Index(fields=["run", "sent_at", "seq"], name="chat_msg_time"),
            models.Index(fields=["run", "sender"], name="chat_msg_sender"),
            models.Index(fields=["run", "external_id"], name="chat_msg_external", condition=~models.Q(external_id="")),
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
    translations = models.JSONField(default=dict, blank=True,
                                    help_text="Evidence label -> id of the translation layer shown under its messages")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "id"]


class ChatExcerpt(models.Model):
    """A time slice across chats ("everything 09:00–11:00 on 3 Mar in all three chats"), kept in one proceeding.

    ``start_at``..``end_at`` (inclusive) are effective times: each chat's clock offset applied, as the
    side-by-side timeline shows them. Each chat with messages in the slice gets one part: an ordinary anchor over
    those whole messages, so notes and evidence work on it as on any run of messages.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="chat_excerpts")
    title = models.CharField(max_length=200, blank=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    display_tz = models.CharField(max_length=64, blank=True, help_text="IANA zone the slice was chosen in")
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_at", "id"]
        constraints = [models.CheckConstraint(condition=models.Q(end_at__gte=models.F("start_at")),
                                              name="chat_excerpt_end_after_start")]


class ChatExcerptPart(models.Model):
    """One chat's messages in an excerpt: the anchor over them and the clock offset used to choose them."""

    excerpt = models.ForeignKey(ChatExcerpt, on_delete=models.CASCADE, related_name="parts")
    source = models.ForeignKey(ChatSource, on_delete=models.PROTECT, related_name="+")
    anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT, related_name="+")
    from_seq = models.PositiveIntegerField()
    to_seq = models.PositiveIntegerField()
    offset_seconds = models.IntegerField(default=0)

    class Meta:
        ordering = ["excerpt", "id"]


class ChatAssistRun(models.Model):
    """One request to an AI to propose how a chat file is read (plan §5.6), and what came of it.

    The AI never writes messages: it proposes a format profile, which the deterministic parser then runs over the
    whole file before anyone sees it. The log keeps what was sent (the masked sample and the sha256 of the whole
    prompt), which AI got it, the proposal, its checks and the outcome. Proposal text is untrusted data.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    class Outcome(models.TextChoices):
        PENDING = "pending", "Waiting for you"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        INVALID = "invalid", "Failed the checks"

    run_id = models.CharField(max_length=36, unique=True)
    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    source = models.ForeignKey(ChatSource, on_delete=models.CASCADE, related_name="assist_runs")
    kind = models.CharField(max_length=30, default="format_profile")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    ai_profile = models.ForeignKey("ai.AiProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    destination = models.CharField(max_length=15)
    base_key = models.CharField(max_length=60, blank=True, help_text="Profile the proposal starts from")
    masked_sample = models.TextField(blank=True)
    input_sha256 = models.CharField(max_length=64, blank=True, help_text="sha256 of the exact prompt sent")
    proposal = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    problems = models.JSONField(default=list, blank=True)
    checks = models.JSONField(default=dict, blank=True)
    outcome = models.CharField(max_length=10, choices=Outcome.choices, default=Outcome.PENDING)
    accepted_key = models.CharField(max_length=60, blank=True)
    error = models.TextField(blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class ChatGroup(models.Model):
    """Chats that are one conversation (parts of a split Teams chat, a zip and its unzipped copy, an export made
    again), named by the person who checked. Only a label over chats: nothing is merged and no chat changes.

    ``same`` False records the opposite decision: these chats were looked at and are not one conversation, so the
    local check does not offer them together again.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="chat_groups")
    label = models.CharField(max_length=200, blank=True)
    note = models.TextField(blank=True)
    same = models.BooleanField(default=True)
    origin = models.CharField(max_length=10, default="local", help_text="local (found by the app), ai or manual")
    ai_run_id = models.CharField(max_length=36, blank=True, help_text="ChatAssistRun.run_id of an AI suggestion")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["label", "id"]

    def __str__(self):
        return self.label or f"Chat group {self.id}"


class ChatGroupMember(models.Model):
    """One chat in a group. The chat is shown through the proceeding's visible chats (its evidence item), never
    straight from this row."""

    group = models.ForeignKey(ChatGroup, on_delete=models.CASCADE, related_name="members")
    source = models.ForeignKey(ChatSource, on_delete=models.CASCADE, related_name="group_memberships")

    class Meta:
        ordering = ["group", "id"]
        constraints = [models.UniqueConstraint(fields=["group", "source"], name="uniq_chat_group_member")]


from .mention_models import ChatMention, ChatMentionDecision  # noqa: E402,F401
from .translation_models import ChatTranslation, TranslationJob, TranslationLayer, TranslationReview  # noqa: E402,F401
from .translation_models import TranscriptTranslation, TranscriptTranslationReview  # noqa: E402,F401
from .language_models import ChatLanguageSetting, MessageLanguage  # noqa: E402,F401
from .compare_models import ChatComparison, ChatComparisonRow, ChatMatchReview  # noqa: E402,F401
from .media_models import ChatMediaFile, ChatMediaIndex, ChatMediaLink  # noqa: E402,F401
from .privilege_models import ChatPrivilegeMark, ChatPrivilegeMarkLog  # noqa: E402,F401
from .section_models import ChatReviewSection, ChatReviewSectionLog  # noqa: E402,F401
from .scope_models import ChatScope, ChatScopeLog  # noqa: E402,F401
from .transcript_models import ChatTranscript, SpeechModel, TranscriptJob, TranscriptReview  # noqa: E402,F401


class ChatReview(models.Model):
    """Private, installation-local staging. Original and parsed rows stay fixed."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT)
    name = models.CharField(max_length=255)
    original = models.BinaryField()
    digest = models.CharField(max_length=64)
    rows = models.JSONField()
    marks = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
    owner_seq = models.PositiveIntegerField(null=True, blank=True)


class ChatReviewPerson(models.Model):
    """A link private to a draft, keyed by the sender's first message."""

    review = models.ForeignKey(ChatReview, on_delete=models.CASCADE, related_name="people")
    sender_seq = models.PositiveIntegerField()
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["review", "sender_seq"], name="unique_review_sender")]


class ChatPersonColour(models.Model):
    """A person's display colour in one case, shared across chat sources."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="+")
    colour = models.CharField(max_length=12, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["proceeding", "party"], name="unique_chat_person_colour")]


class ChatReviewBookmark(models.Model):
    """Owner-only route from filed text back to its private source."""

    review = models.ForeignKey(ChatReview, on_delete=models.CASCADE, related_name="bookmarks")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="+")
    first_seq = models.PositiveIntegerField()
    message_count = models.PositiveIntegerField()
    ranges = models.JSONField(default=list, db_default=[])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["version", "review"], name="chat_bookmark_version_review")]


class ChatReviewLink(models.Model):
    """Private navigation only. Kept on the import owner's installation along with the review."""

    review = models.ForeignKey(ChatReview, on_delete=models.CASCADE, related_name="record_links")
    target_kind = models.CharField(max_length=24)
    target_uuid = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["review", "target_kind", "target_uuid"], name="chat_review_link_unique"),
        ]
        indexes = [models.Index(fields=["target_kind", "target_uuid"], name="chat_review_link_target")]
