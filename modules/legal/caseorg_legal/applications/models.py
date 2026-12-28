"""Applications, relief requests, hearing occurrences, court determinations, and order terms."""

from datetime import date

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import Proceeding, ProceedingParty


class Application(models.Model):
    class Route(models.TextChoices):
        RULE_8_1 = "rule_8_1", "Rule 8-1 ordinary application"
        CONSENT_8_3 = "consent_8_3", "Rule 8-3 consent"
        WITHOUT_NOTICE_8_4 = "without_notice_8_4", "Rule 8-4 without notice"
        SHORT_NOTICE_8_5 = "short_notice_8_5", "Rule 8-5 short notice"
        WRITTEN_8_6 = "written_8_6", "Rule 8-6 written submissions"
        SUMMARY_TRIAL_9_7 = "summary_trial_9_7", "Rule 9-7 summary trial"
        PETITION_16_1 = "petition_16_1", "Rule 16-1 petition"
        OTHER = "other", "Other procedure"

    class Status(models.TextChoices):
        PREPARING = "preparing", "Preparing"
        SERVED = "served", "Served"
        SET = "set", "Set"
        HEARD = "heard", "Heard"
        DECIDED = "decided", "Decided"
        ADJOURNED = "adjourned", "Adjourned"
        WITHDRAWN = "withdrawn", "Withdrawn"
        RESOLVED = "resolved", "Resolved"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="applications")
    title = models.CharField(max_length=240)
    route = models.CharField(max_length=32, choices=Route.choices, default=Route.RULE_8_1)
    rule_profile_date = models.DateField(default=date(2026, 10, 1))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PREPARING)
    applicant = models.ForeignKey(
        ProceedingParty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="applications_brought",
    )
    respondents = models.ManyToManyField(
        ProceedingParty,
        blank=True,
        related_name="applications_responded",
    )
    brought_by_other_side = models.BooleanField(default=False)
    notice_family = models.ForeignKey(
        "register.DocumentFamily",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    hearing_notice_family = models.ForeignKey(
        "register.DocumentFamily",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.title}"



class ApplicationRespondent(models.Model):
    """Who an application is against: a party, or a group whose members are covered as they change.

    ``Application.respondents`` is kept as the expanded list (services.set_respondents), so code that reads
    it, such as each respondent's positions, keeps working.
    """

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="respondent_links")
    party = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="application_links"
    )
    group = models.ForeignKey(
        "cases.PartyGroup", null=True, blank=True, on_delete=models.PROTECT, related_name="application_links"
    )
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        verbose_name = "application respondent"
        ordering = ["application", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(party__isnull=False) & Q(group__isnull=True))
                | (Q(party__isnull=True) & Q(group__isnull=False)),
                name="application_respondent_one_target",
            ),
            models.UniqueConstraint(
                fields=["application", "party"], condition=Q(party__isnull=False), name="uniq_application_party"
            ),
            models.UniqueConstraint(
                fields=["application", "group"], condition=Q(group__isnull=False), name="uniq_application_group"
            ),
        ]

class ApplicationRequest(models.Model):
    class Disposition(models.TextChoices):
        PENDING = "pending", "Pending"
        GRANTED = "granted", "Granted"
        GRANTED_MODIFIED = "granted_modified", "Granted with modifications"
        REFUSED = "refused", "Refused"
        ADJOURNED = "adjourned", "Adjourned"
        WITHDRAWN = "withdrawn", "Withdrawn"
        RESERVED = "reserved", "Reserved"
        OTHER = "other", "Other"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="requests")
    order_index = models.PositiveIntegerField(default=1)
    summary = models.CharField(max_length=240)
    exact_text = models.TextField(blank=True)
    factual_basis = models.TextField(blank=True)
    legal_basis = models.TextField(blank=True)
    draft_order_terms = models.TextField(blank=True)
    speaking_notes = models.TextField(blank=True)
    claim = models.ForeignKey(
        "cases.ClaimIssue",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="application_requests",
    )
    disposition = models.CharField(max_length=24, choices=Disposition.choices, default=Disposition.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order_index", "id"]

    def __str__(self) -> str:
        return f"{self.application_id} · #{self.order_index} {self.summary}"


class RequestResponsePosition(models.Model):
    class Stance(models.TextChoices):
        CONSENTS = "consents", "Consents"
        OPPOSES = "opposes", "Opposes"
        NO_POSITION = "no_position", "No position"
        PARTLY = "partly", "Partly consents / opposes"
        NO_RESPONSE = "no_response", "No response"

    request = models.ForeignKey(ApplicationRequest, on_delete=models.CASCADE, related_name="positions")
    respondent = models.ForeignKey(
        ProceedingParty, on_delete=models.CASCADE, related_name="request_positions"
    )
    stance = models.CharField(max_length=20, choices=Stance.choices, default=Stance.NO_RESPONSE)
    source_version = models.ForeignKey(
        "register.DocumentFamilyVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    passage_ref = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["request", "respondent"], name="uniq_request_respondent_position"
            )
        ]


class ApplicationMaterial(models.Model):
    class Role(models.TextChoices):
        NOTICE = "notice", "Notice of application"
        RESPONSE = "response", "Application response"
        SUPPORTING_AFFIDAVIT = "supporting_affidavit", "Supporting affidavit"
        PREVIOUSLY_FILED_AFFIDAVIT = "previously_filed_affidavit", "Previously filed affidavit"
        REPLY_AFFIDAVIT = "reply_affidavit", "Reply affidavit"
        HEARING_NOTICE = "hearing_notice", "Notice of hearing"
        DRAFT_ORDER = "draft_order", "Draft order"
        WRITTEN_ARGUMENT = "written_argument", "Written argument"
        AUTHORITIES = "authorities", "Book of authorities"
        OTHER = "other", "Other material"

    class FiledOrServed(models.TextChoices):
        DRAFT = "draft", "Draft"
        SERVED_UNFILED = "served_unfiled", "Served (unfiled)"
        FILED = "filed", "Filed"
        RELIED_ON = "relied_on", "Relied on"
        EXCLUDED = "excluded", "Excluded"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="materials")
    family = models.ForeignKey(
        "register.DocumentFamily", on_delete=models.CASCADE, related_name="application_materials"
    )
    version = models.ForeignKey(
        "register.DocumentFamilyVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    role = models.CharField(max_length=32, choices=Role.choices, default=Role.SUPPORTING_AFFIDAVIT)
    filed_or_served = models.CharField(
        max_length=20, choices=FiledOrServed.choices, default=FiledOrServed.SERVED_UNFILED
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class HearingOccurrence(models.Model):
    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        RESERVED = "reserved", "Reserved"
        SET = "set", "Set"
        HEARD = "heard", "Heard"
        ADJOURNED_DATE = "adjourned_date", "Adjourned to date"
        ADJOURNED_GENERALLY = "adjourned_generally", "Adjourned generally"
        RESET = "reset", "Reset"
        REMOVED = "removed", "Removed"
        CONSENT_RESOLVED = "consent_resolved", "Resolved by consent"
        CONTINUED = "continued", "Continued"
        DECISION_RESERVED = "decision_reserved", "Decision reserved"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="hearings")
    sequence_number = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PROPOSED)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    location = models.CharField(max_length=160, blank=True)
    judicial_officer = models.CharField(max_length=160, blank=True)
    binder_edition = models.ForeignKey(
        "binders.BinderEdition",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="hearing_occurrences",
    )
    what_happened = models.TextField(blank=True)
    directions = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sequence_number", "id"]


class CourtDetermination(models.Model):
    class SourceQuality(models.TextChoices):
        PROVISIONAL_NOTE = "provisional_note", "Provisional note"
        CLERK_NOTE = "clerk_note", "Clerk's note"
        TRANSCRIPT = "transcript", "Transcript"
        ENDORSEMENT = "endorsement", "Endorsement"
        REASONS = "reasons", "Reasons for judgment"
        ENTERED_ORDER = "entered_order", "Entered order"

    # An order made without an application (a case plan order, say) names its case itself; any other has one through it.
    application = models.ForeignKey(
        Application, null=True, blank=True, on_delete=models.CASCADE, related_name="determinations"
    )
    proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.CASCADE, related_name="direct_orders",
        help_text="The case, only for an order made without an application",
    )
    hearing = models.ForeignKey(
        HearingOccurrence,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="determinations",
    )
    pronounced_on = models.DateField(null=True, blank=True)
    entered_on = models.DateField(null=True, blank=True)
    reasons_released_on = models.DateField(null=True, blank=True)
    judicial_officer = models.CharField(max_length=160, blank=True)
    source_quality = models.CharField(
        max_length=24, choices=SourceQuality.choices, default=SourceQuality.PROVISIONAL_NOTE
    )
    order_family = models.ForeignKey(
        "register.DocumentFamily",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    costs_treatment = models.CharField(max_length=200, blank=True)
    summary = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pronounced_on", "created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(application__isnull=False, proceeding__isnull=True)
                | models.Q(application__isnull=True, proceeding__isnull=False),
                name="determination_application_or_case",
            )
        ]

    @property
    def case(self) -> Proceeding:
        return self.application.proceeding if self.application_id else self.proceeding


class OrderTerm(models.Model):
    class Kind(models.TextChoices):
        OPERATIVE_TERM = "operative_term", "Operative term"
        FACTUAL_FINDING = "factual_finding", "Factual finding"
        LEGAL_RULING = "legal_ruling", "Legal ruling"
        OBSERVATION = "observation", "Observation"
        DIRECTION = "direction", "Direction"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLIED = "complied", "Complied"
        BREACH_ALLEGED = "breach_alleged", "Breach alleged"
        EXTENDED = "extended", "Extended"
        VARIED = "varied", "Varied"
        STAYED = "stayed", "Stayed"
        SATISFIED = "satisfied", "Satisfied"
        APPEALED = "appealed", "Appealed"
        REPLACED = "replaced", "Replaced"
        SET_ASIDE = "set_aside", "Set aside"

    determination = models.ForeignKey(CourtDetermination, on_delete=models.CASCADE, related_name="terms")
    request = models.ForeignKey(
        ApplicationRequest,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="order_terms",
    )
    term_number = models.PositiveIntegerField(default=1)
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.OPERATIVE_TERM)
    exact_text = models.TextField()
    party_bound = models.ForeignKey(
        ProceedingParty,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="bound_order_terms",
    )
    due_date = models.DateField(null=True, blank=True)
    trigger_event = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    linked_task = models.ForeignKey(
        "tasks.Task",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="order_terms",
    )
    compliance_family = models.ForeignKey(
        "register.DocumentFamily",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    notes = models.TextField(blank=True)
    # Where the court said it (see pinpoints.py). A term without all of this stays usable here, but it never shows
    # on a proof map as something the court decided.
    source_version = models.ForeignKey(
        "register.DocumentFamilyVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="order_terms",
        help_text="The order or reasons it is written in",
    )
    source_page = models.PositiveIntegerField(null=True, blank=True)
    source_paragraph = models.CharField(max_length=30, blank=True, default="", db_default="")
    scope = models.TextField(
        blank=True, default="", db_default="", help_text="What the ruling covers and who it binds, e.g. interim only"
    )
    # What a person adds so the term can be followed (see terms.py, requirements.py).
    summary = models.CharField(
        max_length=240, blank=True, default="", db_default="", help_text="A short sentence for lists; blank shows the exact words"
    )
    due_basis = models.CharField(
        max_length=12, blank=True, default="", db_default="", help_text="Where the date comes from (court_calendar/due.py)"
    )
    due_basis_note = models.CharField(
        max_length=300, blank=True, default="", db_default="", help_text="How a worked-out date was worked out"
    )
    due_counted_from = models.DateField(null=True, blank=True, help_text="The day a worked-out date was counted from")
    done_on = models.DateField(null=True, blank=True, help_text="The day it was done, as a person recorded it")
    changed_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="changes",
        help_text="The term of a later order that took this one's place",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["term_number", "id"]
