"""Court & trial dates and one-way external calendar sync models.

Strictly scoped to court & trial dates (trials, pre-trial conferences, hearings,
court-ordered deadlines). Never syncs factual chronology, evidence, or privileged notes.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding


class CourtDate(models.Model):
    """A scheduled court, trial, or procedural deadline date for a proceeding."""

    class Kind(models.TextChoices):
        TRIAL = "trial", "Trial"
        PRE_TRIAL = "pre_trial", "Pre-trial / Trial Management Conference"
        CASE_PLANNING = "case_planning", "Case Planning Conference"
        JUDICIAL_CONFERENCE = "judicial_conference", "Judicial Case Conference"
        SETTLEMENT = "settlement", "Settlement / Mediation Conference"
        APPEARANCE = "appearance", "Court Appearance / Mention"
        DEADLINE = "deadline", "Court / Filing Deadline"
        OTHER = "other", "Other Court Date"

    class Status(models.TextChoices):
        TENTATIVE = "tentative", "Tentative"
        SCHEDULED = "scheduled", "Scheduled"
        ADJOURNED = "adjourned", "Adjourned"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="court_dates")
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.TRIAL)
    title = models.CharField(max_length=240)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField(null=True, blank=True)
    all_day = models.BooleanField(default=False)
    timezone = models.CharField(max_length=64, default="America/Vancouver")
    location = models.CharField(max_length=200, blank=True, help_text="Courthouse, courtroom, or dial-in")
    judicial_officer = models.CharField(max_length=160, blank=True)
    reminder_minutes = models.PositiveIntegerField(null=True, blank=True, default=60)
    court_notes = models.TextField(
        blank=True,
        help_text="Court-safe logistical notes only (never privileged strategy or evidence)",
    )
    source_label = models.CharField(
        max_length=40, blank=True, default="",
        help_text="The letter, email or attachment this date was taken from (e.g. MSG-0333)",
    )
    # A reply date is a deadline that names the document to reply to (see reply.py). One row for each party.
    reply_to = models.ForeignKey(
        "register.DocumentFamily", null=True, blank=True, on_delete=models.SET_NULL, related_name="reply_dates",
        help_text="The court document to reply to",
    )
    reply_party = models.ForeignKey(
        "cases.ProceedingParty", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="Who must reply",
    )
    # Where the date comes from. Never sent to an outside calendar.
    basis = models.CharField(
        max_length=12, blank=True, default="", db_default="",
        help_text="court, document, agreed or worked_out (due.py); empty: nobody has said",
    )
    basis_note = models.CharField(
        max_length=300, blank=True, default="", db_default="", help_text="The order, page, letter or rule"
    )
    counted_from = models.DateField(null=True, blank=True, help_text="The day a worked-out date was counted from")
    counted_event = models.ForeignKey(
        "register.ProceduralEvent", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="The recorded step that day comes from, e.g. service",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_at", "id"]
        indexes = [models.Index(fields=["proceeding", "start_at"])]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.get_kind_display()} · {self.title}"


class CalendarAccount(models.Model):
    """External calendar connection (Microsoft Graph or CalDAV).

    Credentials are never stored in the database; secret_env_var names the server
    environment variable holding the OAuth bearer token or CalDAV app password.
    """

    class Kind(models.TextChoices):
        MICROSOFT_GRAPH = "microsoft_graph", "Microsoft 365 / Outlook (Graph)"
        CALDAV = "caldav", "CalDAV (Apple iCloud / Fastmail / Nextcloud)"

    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    caldav_url = models.CharField(
        max_length=400,
        blank=True,
        help_text="CalDAV server or calendar-home URL (required for CalDAV)",
    )
    username = models.CharField(max_length=200, blank=True, help_text="Account email or CalDAV username")
    secret_env_var = models.CharField(
        max_length=120,
        help_text="Server environment variable holding the OAuth token (Graph) or app password (CalDAV)",
    )
    shared_mailbox = models.CharField(
        max_length=200,
        blank=True,
        help_text="Optional Microsoft 365 shared mailbox email for firm/shared calendars",
    )
    calendar_id = models.CharField(
        max_length=400,
        blank=True,
        help_text="Default target calendar ID (Graph) or collection URL (CalDAV)",
    )
    calendar_name = models.CharField(max_length=200, blank=True)
    include_court_dates = models.BooleanField(default=True)
    include_hearings = models.BooleanField(default=True)
    include_order_deadlines = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_kind_display()})"


class ProceedingCalendarTarget(models.Model):
    """Optional per-case target calendar override for a CalendarAccount."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="calendar_targets")
    account = models.ForeignKey(CalendarAccount, on_delete=models.CASCADE, related_name="proceeding_targets")
    calendar_id = models.CharField(max_length=400)
    calendar_name = models.CharField(max_length=200, blank=True)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "account"], name="uniq_proceeding_calendar_account")
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code} -> {self.calendar_name or self.calendar_id}"


class CalendarSyncEvent(models.Model):
    """Tracks each court/trial date pushed to an external calendar for idempotent one-way sync."""

    class SourceKind(models.TextChoices):
        COURT_DATE = "court_date", "Court / trial date"
        HEARING = "hearing", "Application hearing"
        ORDER_DEADLINE = "order_deadline", "Order compliance deadline"

    account = models.ForeignKey(CalendarAccount, on_delete=models.CASCADE, related_name="synced_events")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="synced_calendar_events")
    source_kind = models.CharField(max_length=24, choices=SourceKind.choices)
    source_id = models.PositiveIntegerField()
    calendar_id = models.CharField(max_length=400)
    external_event_id = models.CharField(max_length=400)
    external_etag = models.CharField(max_length=200, blank=True)
    payload_hash = models.CharField(max_length=64)
    last_synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "source_kind", "source_id"],
                name="uniq_calendar_sync_source",
            )
        ]
        indexes = [models.Index(fields=["account", "proceeding"])]

    def __str__(self) -> str:
        return f"{self.account_id}:{self.source_kind}:{self.source_id} -> {self.external_event_id}"
