"""Names and dates found by a document scan (local work rows) and the reviewer decisions about them (case records)."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class MentionRow(models.Model):
    """One name or date candidate at exact code-point offsets into ``block.text``, or one block left unread.

    ``candidates`` are the people the frozen dictionary offered when the batch ran. Only a reviewer decides who a name
    is; nothing here creates, links or merges a person. ``fingerprint`` identifies the occurrence in this reading and
    ``source_key`` the same text at the same place in another reading of identical bytes. Neither includes the
    candidates, so a later decision survives a change of names.
    """

    class Kind(models.TextChoices):
        NAME = "name", "Name"
        DATE = "date", "Date"
        UNREAD = "unread", "Not read"

    item = models.ForeignKey("analysis.DocumentJobItem", related_name="mentions", on_delete=models.CASCADE)
    block = models.ForeignKey("extraction.SourceBlock", on_delete=models.CASCADE, related_name="+")
    locator = models.CharField(max_length=220, help_text="page:<n>, key:<block key>, or order:<n> for unread text")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    start = models.PositiveIntegerField(default=0)
    end = models.PositiveIntegerField(default=0)
    written = models.CharField(max_length=300, blank=True, help_text="block.text[start:end], exactly")
    term = models.CharField(max_length=300, blank=True, help_text="Names: the form that matched")
    candidates = models.JSONField(default=list, help_text="Names: person ids offered; more than one is undecided")
    readings = models.JSONField(default=list, help_text="Dates: YYYY-MM-DD, YYYY-MM or --MM-DD")
    precision = models.CharField(max_length=20, blank=True)
    segment = models.CharField(max_length=12, blank=True, help_text="Email part, such as quote or signature")
    reason = models.CharField(max_length=32, blank=True, help_text="Unread: why the text was not matched")
    fingerprint = models.CharField(max_length=64)
    source_key = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "fingerprint"], name="di_unique_mention")]
        indexes = [models.Index(fields=["item", "kind"], name="di_mention_kind")]

    def __str__(self):
        return f"MentionRow {self.pk} ({self.kind})"


class MentionDecision(models.Model):
    """A reviewer's decision about one name or date in one reading, cited by an anchor on its exact text.

    Append-only. At most one final decision per proceeding and occurrence; "Keep the wording, decide later" is a
    separate open row, so a date left open can still get a reading. A decision never merges or edits a person: "This
    is X" links the occurrence to X, and "A new person" records the explicit creation the reviewer asked for.
    ``provenance`` holds the reading, source hash, source key, rule, engine, the text as written, the candidates as
    matched and as shown, the date readings and precision, the reviewer and any rejections made with it.
    """

    class Kind(models.TextChoices):
        NAME = "name", "Name"
        DATE = "date", "Date"

    class Outcome(models.TextChoices):
        LINKED = "linked", "This is the person"
        NONE_OF_THEM = "none_of_them", "None of these people"
        NOT_PERSON = "not_person", "Not a person's name"
        CREATED = "created", "A new person"
        DATE_READING = "date_reading", "Date reading chosen"
        KEEP_READINGS = "keep_readings", "Wording kept, decide later"
        NOT_DATE = "not_date", "Not a date"

    NAME_OUTCOMES = (Outcome.LINKED, Outcome.NONE_OF_THEM, Outcome.NOT_PERSON, Outcome.CREATED)
    DATE_OUTCOMES = (Outcome.DATE_READING, Outcome.KEEP_READINGS, Outcome.NOT_DATE)
    WITH_PERSON = (Outcome.LINKED, Outcome.CREATED)

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="+")
    anchor = models.ForeignKey("citations.Anchor", on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    fingerprint = models.CharField(max_length=64)
    locator = models.CharField(max_length=220)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    party = models.ForeignKey("cases.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reading = models.CharField(max_length=10, blank=True, help_text="Date chosen: YYYY-MM-DD, YYYY-MM or --MM-DD")
    provenance = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["proceeding", "locator"], name="di_mention_location")]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "fingerprint"], condition=~Q(outcome="keep_readings"),
                                    name="di_mention_decision"),
            models.UniqueConstraint(fields=["proceeding", "fingerprint"], condition=Q(outcome="keep_readings"),
                                    name="di_mention_open"),
            models.CheckConstraint(
                condition=Q(kind="name", outcome__in=["linked", "none_of_them", "not_person", "created"])
                | Q(kind="date", outcome__in=["date_reading", "keep_readings", "not_date"]),
                name="di_mention_outcome"),
            models.CheckConstraint(
                condition=Q(outcome__in=["linked", "created"], party__isnull=False)
                | (~Q(outcome__in=["linked", "created"]) & Q(party__isnull=True)),
                name="di_mention_party"),
            models.CheckConstraint(
                condition=(Q(outcome="date_reading") & ~Q(reading="")) | (~Q(outcome="date_reading") & Q(reading="")),
                name="di_mention_reading"),
        ]

    def __str__(self):
        return f"MentionDecision {self.pk} ({self.outcome})"
