"""Chronology: events, the accounts that date them, who took part, and how they connect.

An Event is a neutral description with a date at a stated precision ("October
2024" stays month-precise; a sort surrogate never shows a made-up day). It may
matter in several proceedings: EventLink rows say which ones, and a cross-case
view shows the event once with those case badges.

EventAccount rows put competing versions and later accounts under the one
event: who asserted it (party or source), the date and wording they gave, when
the account was made, and the evidence it rests on. An account is returned in a
proceeding only when its evidence is permitted there (documents.scope) and,
if it is tied to one proceeding, only there.
"""

import calendar
from datetime import date

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.citations.models import Anchor


class Precision(models.TextChoices):
    DAY = "day", "Day"
    MONTH = "month", "Month"
    YEAR = "year", "Year"
    UNKNOWN = "unknown", "Unknown"


def normalize_date(value: date | None, precision: str, *, end: bool = False) -> date | None:
    """Store month/year dates on their first day (start) so sorting is stable.

    The stored day is a surrogate; format_date never shows it for coarser precision.
    """
    if value is None or precision == Precision.UNKNOWN:
        return None
    if precision == Precision.MONTH:
        return value.replace(day=1)
    if precision == Precision.YEAR:
        return value.replace(month=1, day=1)
    return value


def format_date(value: date | None, precision: str) -> str:
    if value is None or precision == Precision.UNKNOWN:
        return "Date unknown"
    if precision == Precision.YEAR:
        return str(value.year)
    if precision == Precision.MONTH:
        return f"{calendar.month_name[value.month]} {value.year}"
    return f"{calendar.month_name[value.month]} {value.day}, {value.year}"


def format_range(start: date | None, end: date | None, precision: str) -> str:
    first = format_date(start, precision)
    if start is None or end is None or end == start or precision == Precision.UNKNOWN:
        return first
    return f"{first} – {format_date(end, precision)}"


class RangeMeaning(models.TextChoices):
    """What a start–end pair means. An interval is not the same as an uncertainty bound."""

    LASTED = "lasted", "Lasted from start to end"
    BETWEEN = "between", "Happened at some point between start and end"


class DateQualifier(models.TextChoices):
    """How exact the stated date is. "before" sorts just ahead of its date, "after" just behind it."""

    ON = "on", "On"
    ABOUT = "about", "About"
    BEFORE = "before", "Before"
    AFTER = "after", "After"


QUALIFIED = (DateQualifier.ABOUT, DateQualifier.BEFORE, DateQualifier.AFTER)
QUALIFIER_RANK = {DateQualifier.BEFORE: 0, DateQualifier.ON: 1, DateQualifier.ABOUT: 1, DateQualifier.AFTER: 2}


class DatedMixin(models.Model):
    precision = models.CharField(max_length=8, choices=Precision.choices, default=Precision.DAY)
    date_start = models.DateField(null=True, blank=True)
    date_end = models.DateField(null=True, blank=True, help_text="End of a range; blank for a single date")
    range_meaning = models.CharField(
        max_length=8, choices=RangeMeaning.choices, default=RangeMeaning.LASTED,
        help_text="Only matters when there is an end date",
    )
    time = models.TimeField(null=True, blank=True, help_text="Time of day, only for day precision and when recorded")
    timezone = models.CharField(max_length=64, blank=True, help_text="IANA zone of the time as recorded, e.g. America/Vancouver")
    date_text = models.CharField(max_length=200, blank=True, help_text="The date exactly as the source words it")
    date_qualifier = models.CharField(
        max_length=8, choices=DateQualifier.choices, default=DateQualifier.ON, db_default=DateQualifier.ON,
        help_text="On, about, before or after the date; only for a single date",
    )
    manual_order = models.IntegerField(
        null=True, blank=True, help_text="Where an undated row sits among the undated rows (lower first)",
    )

    class Meta:
        abstract = True

    @property
    def time_label(self) -> str | None:
        if self.time is None:
            return None
        timespec = "auto" if self.time.second or self.time.microsecond else "minutes"
        return self.time.isoformat(timespec=timespec)

    @property
    def date_label(self) -> str:
        label = format_range(self.date_start, self.date_end, self.precision)
        if self.date_end and self.date_end != self.date_start and self.range_meaning == RangeMeaning.BETWEEN:
            label = (f"Between {format_date(self.date_start, self.precision)}"
                     f" and {format_date(self.date_end, self.precision)}")
        if self.time is not None and self.precision == Precision.DAY:
            label += f", {self.time_label}"
            if self.timezone:
                label += f" ({self.timezone})"
        if self.date_start and not self.date_end and self.date_qualifier in QUALIFIED:
            label = f"{self.date_qualifier} {label}"
        return label


class Event(DatedMixin):
    class Kind(models.TextChoices):
        CORE = "core", "Core event"
        CONTEXT = "context", "Context"

    description = models.TextField(help_text="Neutral description of what happened")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.CORE)
    is_synthetic = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="", db_default="", help_text="Working notes on the event")
    archived_at = models.DateTimeField(
        null=True, blank=True, help_text="Archived events are kept, hidden from the list, and can be restored",
    )
    merged_into = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="merged_from",
        help_text="The event this one was merged into; Undo restores it",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [F("date_start").asc(nulls_last=True), "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(precision="unknown", date_start__isnull=True, date_end__isnull=True)
                           | (~Q(precision="unknown") & Q(date_start__isnull=False))),
                name="event_date_matches_precision",
            ),
            models.CheckConstraint(
                condition=Q(date_end__isnull=True) | Q(date_end__gte=F("date_start")),
                name="event_range_ordered",
            ),
            models.CheckConstraint(condition=Q(time__isnull=True) | Q(precision="day"), name="event_time_needs_day"),
        ]

    def __str__(self) -> str:
        return f"{self.date_label}: {self.description[:60]}"


class EventLink(models.Model):
    """The event matters in this proceeding. Visibility starts here."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="links")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="event_links")
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "event"]
        constraints = [models.UniqueConstraint(fields=["event", "proceeding"], name="uniq_event_proceeding")]


class EventTag(models.Model):
    """A free descriptive tag on an event, reusing the evidence tags (``review.Tag``). Not a dispute or issue."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="event_tags")
    tag = models.ForeignKey("review.Tag", on_delete=models.PROTECT, related_name="event_tags")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event", "tag__name", "id"]
        constraints = [models.UniqueConstraint(fields=["event", "tag"], name="uniq_event_tag")]


class ClaimEvent(models.Model):
    """How an event bears on one claim: the core event, or earlier/later context."""

    class Role(models.TextChoices):
        CORE = "core", "Core"
        EARLIER_CONTEXT = "earlier_context", "Earlier context"
        LATER_CONTEXT = "later_context", "Later context"

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="event_links")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="claim_links")
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.CORE)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["claim", "id"]
        constraints = [models.UniqueConstraint(fields=["claim", "event"], name="uniq_claim_event")]


class EventAccount(DatedMixin):
    """One version of the event: who says it happened when, and on what evidence."""

    class Relation(models.TextChoices):
        ORIGINAL = "original", "Original record"
        LATER_ACCOUNT = "later_account", "Later account"
        COMPETING = "competing", "Competing version"
        CORROBORATING = "corroborating", "Corroboration"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="accounts")
    relation = models.CharField(max_length=15, choices=Relation.choices, default=Relation.ORIGINAL)
    party = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.PROTECT, related_name="event_accounts",
        help_text="Who asserts this version",
    )
    source_text = models.CharField(max_length=300, blank=True, help_text="Attribution, e.g. Affidavit #1, para. 4")
    wording = models.TextField(blank=True, help_text="What the source says, or a close paraphrase")
    recorded_on = models.DateField(null=True, blank=True, help_text="When this account was given or written")
    proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="event_accounts",
        help_text="If set, the account is only shown in this proceeding",
    )
    evidence_use = models.ForeignKey(
        "arguments.EvidenceUse", null=True, blank=True, on_delete=models.PROTECT, related_name="event_accounts"
    )
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="event_accounts"
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event", F("recorded_on").asc(nulls_last=True), "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(evidence_use__isnull=True) | Q(anchor__isnull=True), name="account_one_source_link"
            ),
            models.CheckConstraint(
                condition=(Q(precision="unknown", date_start__isnull=True, date_end__isnull=True)
                           | (~Q(precision="unknown") & Q(date_start__isnull=False))),
                name="account_date_matches_precision",
            ),
            models.CheckConstraint(condition=Q(time__isnull=True) | Q(precision="day"), name="account_time_needs_day"),
        ]


class EventRole(models.Model):
    class Role(models.TextChoices):
        ACTOR = "actor", "Actor"
        RECIPIENT = "recipient", "Recipient"
        AUTHOR = "author", "Author"
        WITNESS = "witness", "Witness"
        MENTIONED = "mentioned", "Mentioned"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="roles")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="event_roles")
    role = models.CharField(max_length=10, choices=Role.choices)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["event", "role", "id"]
        constraints = [models.UniqueConstraint(fields=["event", "party", "role"], name="uniq_event_party_role")]


class EventRelation(models.Model):
    """A directed, attributed assertion that one event bears on another.

    Direction is meaningful: PRECEDES is temporal order
    only; CAUSES, CONTRIBUTED_TO and RESULTED_IN are someone's causal assertion,
    never inferred from chronology; ALTERNATIVE_EXPLANATION is a competing
    account of the target event. Parallel relations between the same events
    are allowed (different proponents, kinds or reasons), each with its own id.

    Review state and dispute state are separate: a reviewed relation can still
    be disputed, and neither makes it a court finding. Its sources
    (RelationSource) say what supports or challenges it; the relation is shown
    in a proceeding only where every source is permitted.
    """

    class Kind(models.TextChoices):
        PRECEDES = "precedes", "Precedes"
        CAUSES = "causes", "Caused"
        CONTRIBUTED_TO = "contributed_to", "Contributed to"
        RESULTED_IN = "resulted_in", "Resulted in"
        DEPENDS_ON = "depends_on", "Depends on"
        ALTERNATIVE_EXPLANATION = "alternative_explanation", "Alternative explanation of"

    class ReviewStatus(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        REVIEWED = "reviewed", "Reviewed"
        REJECTED = "rejected", "Rejected"

    class DisputeState(models.TextChoices):
        UNKNOWN = "unknown", "Not yet known"
        UNDISPUTED = "undisputed", "Not disputed"
        DISPUTED = "disputed", "Disputed"

    from_event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="relations_out")
    to_event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="relations_in")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    explanation = models.TextField(blank=True)
    proponent = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.PROTECT, related_name="event_relations",
        help_text="Who advances this relationship; blank for the analyst's own working hypothesis",
    )
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    dispute_state = models.CharField(max_length=10, choices=DisputeState.choices, default=DisputeState.UNKNOWN)
    proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="event_relations",
        help_text="If set, the relationship is only proposed in this proceeding",
    )
    revision = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["from_event", "id"]
        constraints = [
            models.CheckConstraint(condition=~Q(from_event=F("to_event")), name="event_relation_not_self"),
        ]
        indexes = [models.Index(fields=["kind", "review_status"])]


class RelationSource(models.Model):
    """A passage that supports, challenges or qualifies one event relation.

    Cites either a case-specific evidence use or a bare anchor (like an
    EventAccount). Visibility is checked per proceeding at read time.
    """

    class Direction(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        QUALIFIES = "qualifies", "Qualifies"

    relation = models.ForeignKey(EventRelation, on_delete=models.CASCADE, related_name="sources")
    evidence_use = models.ForeignKey(
        "arguments.EvidenceUse", null=True, blank=True, on_delete=models.PROTECT, related_name="relation_sources"
    )
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="relation_sources"
    )
    direction = models.CharField(max_length=10, choices=Direction.choices, default=Direction.SUPPORTS)
    explanation = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["relation", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(evidence_use__isnull=True) & Q(anchor__isnull=False))
                | (Q(evidence_use__isnull=False) & Q(anchor__isnull=True)),
                name="relation_source_one_link",
            ),
        ]

    @property
    def cited_anchor(self):
        return self.evidence_use.anchor if self.evidence_use_id else self.anchor
