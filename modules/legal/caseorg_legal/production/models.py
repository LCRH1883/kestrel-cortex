"""Productions: numbered sets of documents given to another party, frozen edition by edition.

- ``Production``         one production in a case (title, who it is for).
- ``ProductionEdition``  draft → frozen. A frozen edition is immutable: the service layer refuses edits and a
                         PostgreSQL trigger (migration 0002) refuses any write to it or its entries, except inside
                         the transaction-local purge used to erase a whole case (``binders.allow_purge``).
- ``ProductionEntry``    one document version in an edition. Its production number (P-0001…) is given at freeze,
                         continues across editions and productions of the case, and is carried into later editions.
- ``RedactionConfirmation``  the user's statement that a version is a redacted copy they checked. Append-only;
                         an item tagged "Needs redaction" can only be produced in a version that has one.
- ``ProductionDelivery``  the user's record that a frozen edition was actually sent: when, how, to whom. Append-only
                         (a correction is a new record); a generated folder alone never counts as sent.
- ``PrivilegeSchedule``  a version of the case's draft Form 22 Part 4 list (documents kept back as privileged):
                         draft → approved ("I have checked this list"). An approved schedule and its rows are
                         immutable (trigger, migration 0004) and carry a snapshot with its sha256.
- ``PrivilegeScheduleRow``  one listed document: its own number (1, 2, 3…, never the EV label), date, the
                         description copied from the assessment's approved public description only, grounds, and the
                         date it was first listed when added in a later version.

Production status ("produced in edition 2", "proposed", …) is derived from these rows, never stored.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem
from caseorg_core.review.models import PrivilegeAssessment


class Format(models.TextChoices):
    PDF = "pdf", "PDF copy"
    NATIVE = "native", "Original file"


class Production(models.Model):
    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="productions")
    title = models.CharField(max_length=200)
    recipient = models.CharField(max_length=200, blank=True, help_text='Who it is for, e.g. "Defendant\'s counsel"')
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["proceeding", "created_at", "id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.title}"


class ProductionEdition(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        FROZEN = "frozen", "Frozen"

    production = models.ForeignKey(Production, on_delete=models.PROTECT, related_name="editions")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    format_default = models.CharField(max_length=10, choices=Format.choices, default=Format.PDF)
    frozen_at = models.DateTimeField(null=True, blank=True)
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    manifest = models.JSONField(null=True, blank=True)
    manifest_sha256 = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["production", "number"]
        constraints = [
            models.UniqueConstraint(fields=["production", "number"], name="uniq_production_edition_number"),
            models.CheckConstraint(condition=Q(number__gte=1), name="production_edition_number_positive"),
            models.CheckConstraint(
                condition=Q(status="draft") | Q(frozen_at__isnull=False, manifest__isnull=False)
                & ~Q(manifest_sha256=""),
                name="frozen_production_edition_has_manifest",
            ),
        ]

    @property
    def is_frozen(self) -> bool:
        return self.status == self.Status.FROZEN

    def __str__(self) -> str:
        return f"{self.production} edition {self.number}"


class ProductionEntry(models.Model):
    edition = models.ForeignKey(ProductionEdition, on_delete=models.PROTECT, related_name="entries")
    order = models.PositiveIntegerField()
    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="production_entries")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="production_entries")
    acquisition = models.ForeignKey(
        Acquisition, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="The permitted copy produced; chosen at freeze",
    )
    format = models.CharField(max_length=10, choices=Format.choices, default=Format.PDF)
    # Given at freeze from the case's series; carried unchanged into later editions.
    production_seq = models.PositiveIntegerField(null=True, blank=True)
    production_number = models.CharField(max_length=30, blank=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    bates_pages = models.JSONField(default=list, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["edition", "order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["edition", "item"], name="uniq_production_entry_item"),
            models.UniqueConstraint(
                fields=["edition", "production_seq"], condition=Q(production_seq__isnull=False),
                name="uniq_production_entry_seq",
            ),
            models.CheckConstraint(
                condition=Q(production_seq__isnull=True, production_number="")
                | Q(production_seq__gte=1) & ~Q(production_number=""),
                name="production_entry_number_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.production_number or 'unnumbered'} → {self.item.label} v{self.version.number}"


class RedactionConfirmation(models.Model):
    """"This version is a redacted copy and I checked the redaction." Append-only; never edited or deleted."""

    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="redaction_confirmations")
    note = models.TextField(blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField()

    class Meta:
        ordering = ["version", "confirmed_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Redaction confirmations are append-only; a new confirmation is a new row")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Redaction confirmations are append-only; a new confirmation is a new row")


class ProductionDelivery(models.Model):
    """"I sent this edition on <date>, by <method>, to <recipient>." Append-only; never edited or deleted."""

    class Method(models.TextChoices):
        EMAIL = "email", "Email"
        MAIL = "mail", "Mail"
        COURIER = "courier", "Courier"
        HAND = "hand", "By hand"
        FILE_SHARE = "file_share", "File sharing link"
        OTHER = "other", "Other"

    edition = models.ForeignKey(ProductionEdition, on_delete=models.PROTECT, related_name="deliveries")
    delivered_on = models.DateField()
    method = models.CharField(max_length=20, choices=Method.choices)
    recipient = models.CharField(max_length=200)
    note = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    class Meta:
        ordering = ["edition", "delivered_on", "recorded_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Delivery records are append-only; a correction is a new record")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Delivery records are append-only; a correction is a new record")


class PrivilegeSchedule(models.Model):
    """One version of the case's draft privilege list (Form 22 Part 4). Not filed or served by the app."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="privilege_schedules")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    based_on = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    snapshot = models.JSONField(null=True, blank=True)
    snapshot_sha256 = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["proceeding", "number"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "number"], name="uniq_privilege_schedule_number"),
            models.CheckConstraint(condition=Q(number__gte=1), name="privilege_schedule_number_positive"),
            models.CheckConstraint(
                condition=Q(status="draft") | Q(approved_at__isnull=False, snapshot__isnull=False)
                & ~Q(snapshot_sha256=""),
                name="approved_privilege_schedule_has_snapshot",
            ),
        ]

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    def __str__(self) -> str:
        return f"{self.proceeding.code} privilege list version {self.number}"


class PrivilegeScheduleRow(models.Model):
    schedule = models.ForeignKey(PrivilegeSchedule, on_delete=models.PROTECT, related_name="rows")
    order = models.PositiveIntegerField()
    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    # The exact assessment row the description and grounds were copied from.
    assessment = models.ForeignKey(PrivilegeAssessment, on_delete=models.PROTECT, related_name="+")
    doc_number = models.PositiveIntegerField()
    doc_date = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    grounds_text = models.CharField(max_length=400, blank=True)
    listed_on = models.DateField(null=True, blank=True, help_text="Set for rows added in a later version")

    class Meta:
        ordering = ["schedule", "order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["schedule", "doc_number"], name="uniq_privilege_row_number"),
            models.CheckConstraint(condition=Q(doc_number__gte=1), name="privilege_row_number_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.schedule} · {self.doc_number}"


class AdmissibilityRecord(models.Model):
    """A dated, sourced review decision for an item in one case."""

    class Status(models.TextChoices):
        UNDECIDED = "undecided", "Undecided"
        DISPUTED = "disputed", "Disputed"
        ADMITTED = "admitted", "Admitted / marked"
        EXCLUDED = "excluded", "Excluded"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT)
    item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices)
    source = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT)
    pinpoint = models.CharField(max_length=160, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["proceeding", "item", "-recorded_at"], name="prod_admiss_case_item")]
