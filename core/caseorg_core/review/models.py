"""Review records: inbox state, import batches, relevance, privilege, restrictions and tags.

Separate structures on purpose: relevance, privilege review,
confidentiality restrictions and descriptive tags are independent. There is no
`is_privileged` boolean anywhere.

ReviewDecision and PrivilegeAssessment are append-only. A change is a new row
whose `supersedes` points at the row it replaces; the current state for a
subject is the row nothing supersedes. Rows are never edited in place.

The privilege vocabulary records the user's own review. The app never makes a
legal determination: these are labels for the reviewer, nothing more.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem


class AppendOnly(models.Model):
    """Refuses in-place updates. History is kept by superseding, never by editing."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError(f"{type(self).__name__} rows are append-only; record a new row instead")
        super().save(*args, **kwargs)


class ImportBatch(models.Model):
    """One user action that brought in one or more files (upload, email export, scan...)."""

    class SourceType(models.TextChoices):
        UPLOAD = "upload", "Uploaded files"
        EMAIL = "email", "Email or mailbox export"
        CHAT = "chat", "Chat export (WhatsApp, SMS, ...)"
        BROWSER = "browser", "Browser capture"
        SCAN = "scan", "Scanned paper"
        MANUAL = "manual", "Manually entered"
        SEED = "seed", "Synthetic demo data"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "In progress"
        COMPLETE = "complete", "Complete"
        PARTIAL = "partial", "Partly failed"
        FAILED = "failed", "Failed"

    source_type = models.CharField(max_length=10, choices=SourceType.choices, default=SourceType.UPLOAD)
    source_detail = models.CharField(max_length=200, blank=True, help_text="Selected account/export, if any")
    request_id = models.CharField(max_length=64, unique=True, help_text="Client idempotency key")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    counts = models.JSONField(default=dict, help_text="e.g. {files, imported, duplicates, failed}")
    manifest = models.JSONField(default=list, help_text="Selected files/messages as submitted")
    scope_suggestion = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="A suggestion only; never a grant",
    )
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    is_synthetic = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Batch {self.id} ({self.get_source_type_display()})"

    def refresh_counts(self) -> None:
        entries = self.entries.all()
        self.counts = {**self.counts, "imported": entries.count()}
        self.save(update_fields=["counts"])


class InboxEntry(models.Model):
    """Review/sorting state of one acquisition. Independent of processing status (E3)."""

    class Status(models.TextChoices):
        UNREVIEWED = "unreviewed", "Not reviewed"
        IN_REVIEW = "in_review", "In review"
        CLASSIFIED = "classified", "Sorted"
        DEFERRED = "deferred", "Set aside for later"
        OUT_OF_SCOPE = "out_of_scope", "Out of scope (kept)"

    # CASCADE: the entry is workflow state for the acquisition, not evidence history.
    acquisition = models.OneToOneField(Acquisition, on_delete=models.CASCADE, related_name="inbox_entry")
    intake_status = models.CharField(max_length=15, choices=Status.choices, default=Status.UNREVIEWED)
    batch = models.ForeignKey(ImportBatch, null=True, blank=True, on_delete=models.SET_NULL, related_name="entries")
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-acquisition__created_at"]
        verbose_name_plural = "inbox entries"


class ReviewDecision(AppendOnly):
    """Reviewer's relevance call for an item (optionally one version, one proceeding/purpose)."""

    class Relevance(models.TextChoices):
        UNREVIEWED = "unreviewed", "Not reviewed"
        RELEVANT = "relevant", "Relevant"
        POTENTIALLY_RELEVANT = "potentially_relevant", "Potentially relevant"
        NOT_RELEVANT = "not_relevant", "Not relevant"

    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="review_decisions")
    version = models.ForeignKey(DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    proceeding = models.ForeignKey(Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    purpose = models.CharField(max_length=40, blank=True)
    relevance = models.CharField(max_length=25, choices=Relevance.choices, default=Relevance.UNREVIEWED)
    rationale = models.TextField(blank=True, help_text="Private to the reviewer")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField()
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="superseded_by"
    )

    class Meta:
        ordering = ["-reviewed_at", "-id"]


class PrivilegeAssessment(AppendOnly):
    """The user's own privilege review of an item, optionally narrowed to a version,
    an acquisition context or a proceeding. A label for review, not a legal ruling."""

    class State(models.TextChoices):
        NOT_ASSESSED = "not_assessed", "Not assessed"
        POTENTIAL = "potential", "Possible privilege — needs review"
        ASSERTED = "asserted", "Privilege claimed"
        REVIEWED_NO_PRIVILEGE = "reviewed_no_privilege", "Reviewed — no privilege claimed"
        DISPUTED = "disputed", "Privilege disputed"
        RELEASED = "released", "Released / waiver recorded"

    class Ground(models.TextChoices):
        SOLICITOR_CLIENT = "solicitor_client", "Solicitor-client"
        LITIGATION = "litigation", "Litigation"
        SETTLEMENT = "settlement", "Settlement"
        OTHER = "other", "Other"

    # States that hold the item (and its family) back from AI and export destinations.
    HOLDING = (State.POTENTIAL, State.ASSERTED, State.DISPUTED)

    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="privilege_assessments")
    version = models.ForeignKey(DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    acquisition = models.ForeignKey(Acquisition, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    proceeding = models.ForeignKey(Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=25, choices=State.choices, default=State.NOT_ASSESSED)
    grounds = models.JSONField(default=list, help_text="Subset of Ground values")
    other_ground = models.CharField(max_length=200, blank=True)
    private_rationale = models.TextField(blank=True, help_text="Never exported or shown outside private review")
    approved_public_description = models.TextField(
        blank=True, help_text="Manually approved non-privileged description (Form 22 Part 4)"
    )
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField()
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="superseded_by"
    )

    class Meta:
        ordering = ["-reviewed_at", "-id"]


class Restriction(models.Model):
    """Confidentiality or use restriction on an item or one acquisition. Separate from privilege.

    Lifting a restriction sets active=False and records who/when/why; the row stays.
    """

    class Category(models.TextChoices):
        PRIVATE = "private", "Private"
        PERSONAL_SENSITIVE = "personal_sensitive", "Personal / sensitive"
        DISCOVERY_USE = "discovery_use_restricted", "Discovery-use restricted"
        SEALED = "sealed", "Sealed / court-order restricted"
        OTHER = "other", "Other restriction"

    class Audience(models.TextChoices):
        ALL = "all", "All uses outside the case file"
        SHARED = "shared", "Only shared outputs and hosted AI"

    item = models.ForeignKey(
        EvidenceItem, null=True, blank=True, on_delete=models.PROTECT, related_name="restrictions"
    )
    acquisition = models.ForeignKey(
        Acquisition, null=True, blank=True, on_delete=models.PROTECT, related_name="restrictions"
    )
    category = models.CharField(max_length=30, choices=Category.choices)
    proceedings = models.ManyToManyField(
        Proceeding, blank=True, related_name="+", help_text="Applies only in these proceedings; empty = everywhere"
    )
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.ALL)
    basis = models.TextField(blank=True, help_text="Order, undertaking or reason (private)")
    other_text = models.CharField(max_length=200, blank=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    lifted_at = models.DateTimeField(null=True, blank=True)
    lifted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    lift_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(item__isnull=False, acquisition__isnull=True)
                | Q(item__isnull=True, acquisition__isnull=False),
                name="restriction_one_target",
            )
        ]


class RestrictionChange(models.Model):
    """Append-only log of a restriction being created or lifted. Never edited or deleted.

    The Restriction row keeps its current state (active, lifted_at, lifted_by, lift_reason) for fast
    policy checks; this log keeps every state transition for history and safety-class sync.
    """

    class Action(models.TextChoices):
        CREATED = "created", "Created"
        LIFTED = "lifted", "Lifted"

    restriction = models.ForeignKey(Restriction, on_delete=models.PROTECT, related_name="changes")
    action = models.CharField(max_length=10, choices=Action.choices)
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    changed_at = models.DateTimeField()

    class Meta:
        ordering = ["restriction", "changed_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("RestrictionChange rows are append-only; a new change is a new row")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("RestrictionChange rows are append-only; a new change is a new row")


class Tag(models.Model):
    """Descriptive label (many per item). Not a privilege or relevance decision."""

    name = models.CharField(max_length=60, unique=True)
    color = models.CharField(max_length=20, blank=True)
    description = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ItemTag(models.Model):
    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="item_tags")
    tag = models.ForeignKey(Tag, on_delete=models.PROTECT, related_name="item_tags")
    proceeding = models.ForeignKey(
        Proceeding, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Tag applied within one proceeding only; null = everywhere",
    )
    added_at = models.DateTimeField(auto_now_add=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "tag"], condition=Q(proceeding__isnull=True), name="uniq_item_tag_global"),
            models.UniqueConstraint(fields=["item", "tag", "proceeding"], name="uniq_item_tag_proceeding"),
        ]


from .reading_models import PageView, ReaderBookmark  # noqa: E402,F401
