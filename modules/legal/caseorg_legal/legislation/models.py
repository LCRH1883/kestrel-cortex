"""Federal and provincial Acts and Regulations, read offline once imported.

The consolidated text (Instrument, Section) is public and proceeding-independent:
it is imported once, on the user's request, from the `justicecanada/laws-lois-xml`
repository (Open Government Licence – Canada) and read offline afterwards. The
network is used only when the user clicks Download/Update (LegislationSource).

What a section means to a case belongs to one proceeding: SectionNote (notes for
this case) and SectionUse (a section pinned to an argument / allegation / element,
with the text as it read when pinned). Re-imports update sections in place, matched
by (instrument code, label), so uses stay valid; a use whose section text has
changed since it was pinned says so.

Provincial laws (Ontario, British Columbia, Alberta) are imported one at a time when
the user clicks, from the province's own site (Ontario e-Laws JSON, BC Laws XML) or
from A2AJ's unofficial text, or from a page the user saved and uploads. They live in
the same Instrument/Section tables, keyed by (jurisdiction, kind, code).
"""

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding

LICENCE_NOTE = (
    "Contains information licensed under the Open Government Licence – Canada. "
    "Source: Department of Justice Canada, consolidated Acts and Regulations "
    "(github.com/justicecanada/laws-lois-xml). Not the official version; see laws-lois.justice.gc.ca."
)



class Jurisdiction(models.TextChoices):
    CANADA = "ca", "Canada (federal)"
    ONTARIO = "on", "Ontario"
    BRITISH_COLUMBIA = "bc", "British Columbia"
    ALBERTA = "ab", "Alberta"


PROVINCES = (Jurisdiction.ONTARIO, Jurisdiction.BRITISH_COLUMBIA, Jurisdiction.ALBERTA)


class LegislationSource(models.Model):
    """One import of the XML repository (the latest row is the current state)."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        DOWNLOADING = "downloading", "Downloading"
        PARSING = "parsing", "Reading"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    ACTIVE = (Status.QUEUED, Status.DOWNLOADING, Status.PARSING)

    commit_sha = models.CharField(max_length=40, blank=True)
    imported_at = models.DateTimeField(null=True, blank=True, help_text="When the import finished")
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    include_regulations = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0, help_text="0-100")
    message = models.CharField(max_length=500, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"Legislation import {self.id} ({self.status})"


class Instrument(models.Model):
    class Kind(models.TextChoices):
        ACT = "act", "Act"
        REGULATION = "regulation", "Regulation"

    class Source(models.TextChoices):
        JUSTICE_XML = "justice_xml", "Justice Canada XML"
        ONTARIO_API = "ontario_api", "Ontario e-Laws"
        BCLAWS_XML = "bclaws_xml", "BC Laws XML"
        A2AJ = "a2aj", "A2AJ (unofficial text)"
        USER_FILE = "user_file", "Saved page uploaded by the user"

    jurisdiction = models.CharField(max_length=4, choices=Jurisdiction.choices, default=Jurisdiction.CANADA)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    code = models.CharField(
        max_length=80, help_text="Federal file stem (C-46), Ontario id (02l24), BC document id, or a citation"
    )
    short_title = models.CharField(max_length=500, blank=True)
    long_title = models.TextField(blank=True)
    citation = models.CharField(max_length=200, blank=True, help_text="e.g. R.S.C. 1985, c. C-46")
    in_force_start = models.DateField(null=True, blank=True, help_text="Consolidation date")
    last_amended = models.DateField(null=True, blank=True)
    repealed = models.BooleanField(default=False, help_text="The whole instrument is repealed")
    source_sha = models.CharField(max_length=40, blank=True)
    official_url = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.JUSTICE_XML)
    source_ref = models.CharField(
        max_length=200, blank=True, help_text='What was fetched: Ontario "02l24", a BC document id, an A2AJ citation'
    )
    currency_date = models.DateField(null=True, blank=True, help_text="Consolidated to / current from")
    fetched_at = models.DateTimeField(null=True, blank=True, help_text="When the text was last fetched or uploaded")
    licence_note = models.TextField(blank=True, help_text="Licence statement shown with the text")
    structured = models.BooleanField(
        default=True, help_text="False when plain text was split into sections by heuristics"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["jurisdiction", "kind", "short_title", "code"]
        constraints = [
            models.UniqueConstraint(fields=["jurisdiction", "kind", "code"], name="uniq_instrument_jur_kind_code"),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def title(self) -> str:
        return self.short_title or self.long_title or self.code


class Section(models.Model):
    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE, related_name="sections")
    label = models.CharField(max_length=80, help_text='e.g. "718.1", "2", "Schedule I"')
    heading = models.CharField(max_length=1000, blank=True, help_text="Marginal note or schedule title")
    path = models.CharField(max_length=1000, blank=True, help_text="Part / division headings above the section")
    text = models.TextField(blank=True)
    text_sha = models.CharField(max_length=64, blank=True, help_text="sha256 of text")
    order = models.PositiveIntegerField(default=0)
    anchor = models.CharField(max_length=120, blank=True)
    # Legacy readers treat this flag as covering both repeal and a retained older copy.
    # Use explicitly_repealed for a statement about the status of the section.
    repealed = models.BooleanField(default=False)
    missing_from_source = models.BooleanField(
        default=False, db_default=False,
        help_text="Kept for a pin or note after the label disappeared from a later import",
    )
    search = SearchVectorField(null=True, editable=False)

    class Meta:
        ordering = ["instrument", "order", "id"]
        constraints = [models.UniqueConstraint(fields=["instrument", "label"], name="uniq_section_label")]
        indexes = [
            GinIndex(fields=["search"], name="legislation_section_fts"),
            models.Index(fields=["instrument", "order"], name="legislation_section_order"),
        ]

    @property
    def explicitly_repealed(self) -> bool:
        return self.repealed and not self.missing_from_source

    def __str__(self) -> str:
        return f"{self.instrument.code} {self.label}"


class SectionNote(models.Model):
    """A note on a section for one proceeding (case strategy stays in its case)."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="section_notes")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="case_notes")
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"Note on {self.section} ({self.proceeding_id})"


class SectionUse(models.Model):
    """A section pinned to an argument, allegation or element in one proceeding."""

    class Role(models.TextChoices):
        SUPPORTING = "supporting", "Supporting"
        ADVERSE = "adverse", "Adverse"
        LIMITING = "limiting", "Limiting"
        DISTINGUISHING = "distinguishing", "Distinguishing"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="section_uses")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="uses")
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.CASCADE, related_name="section_uses"
    )
    argument = models.ForeignKey(
        "arguments.Argument", null=True, blank=True, on_delete=models.CASCADE, related_name="section_uses"
    )
    element = models.ForeignKey(
        "analysis.LegalElement", null=True, blank=True, on_delete=models.CASCADE, related_name="section_uses",
        help_text="Legal element this section governs; claim is then the element's claim",
    )
    role = models.CharField(max_length=15, choices=Role.choices, default=Role.SUPPORTING)
    proposition = models.TextField(help_text="What the section stands for here, in the user's own words")
    note = models.TextField(blank=True)
    text_snapshot = models.TextField(blank=True, help_text="Section text when it was pinned")
    snapshot_sha = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(claim__isnull=False) | Q(argument__isnull=False),
                name="section_use_has_target",
            ),
            models.UniqueConstraint(
                fields=["section", "argument"], condition=Q(argument__isnull=False), name="uniq_section_argument"
            ),
            models.UniqueConstraint(
                fields=["section", "claim"], condition=Q(argument__isnull=True, element__isnull=True),
                name="uniq_section_claim",
            ),
            models.UniqueConstraint(
                fields=["section", "element"], condition=Q(element__isnull=False), name="uniq_section_element"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.section} in {self.proceeding_id}"

    @property
    def changed_since_pinned(self) -> bool:
        return bool(self.snapshot_sha) and self.snapshot_sha != self.section.text_sha


class ProvincialCatalogueEntry(models.Model):
    """One law listed in a province's catalogue (Ontario's sitemaps), stored so browsing works offline."""

    jurisdiction = models.CharField(max_length=4, choices=Jurisdiction.choices)
    kind = models.CharField(max_length=10, choices=Instrument.Kind.choices)
    ref = models.CharField(max_length=80, help_text='The province\'s id, e.g. Ontario "02l24" or "900194"')
    title = models.CharField(max_length=1000, help_text="Name of the law")
    citation = models.CharField(max_length=300, blank=True)
    official_url = models.CharField(max_length=300)
    currency_date = models.DateField(null=True, blank=True)
    last_modified = models.DateField(null=True, blank=True)
    refreshed_at = models.DateTimeField()

    class Meta:
        ordering = ["jurisdiction", "kind", "title", "ref"]
        constraints = [
            models.UniqueConstraint(fields=["jurisdiction", "kind", "ref"], name="uniq_catalogue_jur_kind_ref"),
        ]

    def __str__(self) -> str:
        return f"{self.jurisdiction} {self.kind} {self.ref}"
