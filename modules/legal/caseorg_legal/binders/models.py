"""Per-case labels, paper binders, their editions and leaf-by-leaf mappings.

Three different numbers are kept apart everywhere:
- PDF page      `source_page`   1-based page index in a pinned DocumentVersion
- Printed label `printed_label` the page number printed on a leaf; may repeat
                                across tabs, volumes and editions
- Binder leaf   `leaf`          physical leaf in a printed volume; unique per
                                (edition, volume)

A frozen edition is immutable. The service layer refuses edits, and a
PostgreSQL trigger (migration 0002) rejects any write to a frozen edition, its
leaves or its placements unless the transaction has explicitly opted in to the
synthetic-data purge (`SET LOCAL binders.allow_purge = 'on'`).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Upper

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion, EvidenceItem


class Audience(models.TextChoices):
    PRIVATE = "private", "Private work product"
    SHAREABLE = "shareable", "Shareable with the court and parties"


class RecordProfile(models.TextChoices):
    PRIVATE_PREP = "private_prep", "Private preparation binder"
    PAPER_APP_RECORD = "paper_app_record", "Ordinary paper application record (Rule 8-1(15))"
    PD72_ELECTRONIC = "pd72_electronic", "Electronic application record (PD-72 pilot)"
    PETITION_RECORD = "petition_record", "Petition record (Rule 16-1(11))"
    CONDENSED_BOOK = "condensed_book", "Condensed book (PD-75)"
    TRIAL_RECORD = "trial_record", "Trial record (Rule 12-3)"
    TRIAL_DOC_BOOK = "trial_doc_book", "Trial document book / authorities (Part 12)"


class CaseAlias(models.Model):
    """A label one proceeding uses for an evidence item, e.g. C1-D017 for EV-0042."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="aliases")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="aliases")
    label = models.CharField(max_length=40)
    namespace = models.CharField(
        max_length=40, blank=True, help_text='Series the label belongs to, e.g. "D", "R", "affidavit exhibit"'
    )
    issuer = models.CharField(max_length=120, blank=True, help_text="Who assigned it, e.g. plaintiff's list")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "label"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "label"], name="uniq_alias_label"),
            models.UniqueConstraint(Upper("label"), "proceeding", name="uniq_alias_label_ci"),
        ]

    def __str__(self) -> str:
        return f"{self.label} → {self.evidence_item.label}"


class Binder(models.Model):
    RecordProfile = RecordProfile

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="binders")
    title = models.CharField(max_length=200)
    purpose = models.TextField(blank=True)
    hearing = models.CharField(max_length=200, blank=True)
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.PRIVATE)
    record_profile = models.CharField(
        max_length=24, choices=RecordProfile.choices, default=RecordProfile.PRIVATE_PREP
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["proceeding", "title", "id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.title}"


class BinderEdition(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        FROZEN = "frozen", "Frozen"

    binder = models.ForeignKey(Binder, on_delete=models.PROTECT, related_name="editions")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    frozen_at = models.DateTimeField(null=True, blank=True)
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    print_settings = models.JSONField(default=dict, blank=True)
    manifest = models.JSONField(null=True, blank=True)
    manifest_sha256 = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["binder", "number"]
        constraints = [
            models.UniqueConstraint(fields=["binder", "number"], name="uniq_binder_edition_number"),
            models.CheckConstraint(
                condition=Q(number__gte=1), name="edition_number_positive"
            ),
            models.CheckConstraint(
                condition=Q(status="draft") | Q(frozen_at__isnull=False, manifest__isnull=False)
                & ~Q(manifest_sha256=""),
                name="frozen_edition_has_manifest",
            ),
        ]

    @property
    def is_frozen(self) -> bool:
        return self.status == self.Status.FROZEN

    def __str__(self) -> str:
        return f"{self.binder} edition {self.number}"


class BinderLeaf(models.Model):
    class Kind(models.TextChoices):
        SOURCE = "source", "Source page"
        COVER = "cover", "Cover or tab sheet"
        INSERT = "insert", "Inserted sheet"
        BLANK = "blank", "Blank leaf"

    edition = models.ForeignKey(BinderEdition, on_delete=models.PROTECT, related_name="leaves")
    volume = models.PositiveSmallIntegerField()
    tab = models.CharField(max_length=20, blank=True)
    leaf = models.PositiveIntegerField(help_text="Physical leaf number in the printed volume")
    printed_label = models.CharField(
        max_length=30, blank=True, help_text="Page number printed on the leaf; may repeat across tabs"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SOURCE)
    version = models.ForeignKey(
        DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="binder_leaves"
    )
    source_page = models.PositiveIntegerField(null=True, blank=True, help_text="1-based PDF page in `version`")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["edition", "volume", "leaf"]
        constraints = [
            models.UniqueConstraint(fields=["edition", "volume", "leaf"], name="uniq_leaf_per_volume"),
            models.CheckConstraint(condition=Q(volume__gte=1) & Q(leaf__gte=1), name="leaf_coords_positive"),
            models.CheckConstraint(
                condition=(Q(kind="source", version__isnull=False, source_page__gte=1))
                | (~Q(kind="source") & Q(version__isnull=True, source_page__isnull=True)),
                name="leaf_source_needs_page",
            ),
        ]
        indexes = [models.Index(fields=["version", "source_page"], name="binders_leaf_src_idx")]

    def __str__(self) -> str:
        return f"vol {self.volume} tab {self.tab} leaf {self.leaf}"


class BinderPlacement(models.Model):
    """A passage or source page range placed on a leaf (several passages may share one leaf)."""

    edition = models.ForeignKey(BinderEdition, on_delete=models.PROTECT, related_name="placements")
    leaf = models.ForeignKey(BinderLeaf, on_delete=models.PROTECT, related_name="placements")
    anchor = models.ForeignKey(
        "citations.Anchor", null=True, blank=True, on_delete=models.PROTECT, related_name="binder_placements"
    )
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="binder_placements")
    page_start = models.PositiveIntegerField()
    page_end = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["edition", "leaf__volume", "leaf__leaf", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(page_start__gte=1) & Q(page_end__gte=models.F("page_start")),
                name="placement_page_range_valid",
            ),
        ]


class CourtExhibit(models.Model):
    """An exhibit number actually assigned at a hearing; separate from working labels."""

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        MARKED = "marked", "Marked"
        WITHDRAWN = "withdrawn", "Withdrawn"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="court_exhibits")
    hearing = models.CharField(max_length=200, blank=True)
    designation = models.CharField(max_length=40, help_text='e.g. "Exhibit 12"')
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="court_exhibits")
    version = models.ForeignKey(
        DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="court_exhibits"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PROPOSED)
    date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "hearing", "designation"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "hearing", "designation"], name="uniq_exhibit_designation"
            ),
        ]


from .exhibit_models import ChatExhibit, ChatExhibitSource  # noqa: E402,F401
