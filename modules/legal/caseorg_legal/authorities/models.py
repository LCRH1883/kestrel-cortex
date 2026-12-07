"""Case law: authorities, paragraph pinpoints and where each pinpoint is used.

An Authority and its pinpoints are proceeding-independent: a decision is
entered once and a paragraph can be pinned to arguments in several matters
without importing it again. Each *use* of a pinpoint (PinpointUse) belongs to
one proceeding.

An authority may point at an imported copy of the judgment (an EvidenceItem)
and a pinpoint at an Anchor in that copy. That copy is evidence like any other:
it is shown, and an anchored quote is returned, only in a proceeding where the
copy is permitted (documents.scope). The URL is reference text and is never
fetched by the server: CanLII fields (database, case id, links) are parsed
offline from text the user pastes, and links are only opened by the user's own
browser (see canlii_links).

Authority.notes are general notes shared across every proceeding. Notes about
how an authority matters to one case are AuthorityNotes, which belong to one
proceeding and are never shown in another.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem


class Authority(models.Model):
    class Source(models.TextChoices):
        MANUAL = "manual", "Entered by hand"
        CANLII = "canlii", "CanLII reference"
        A2AJ = "a2aj", "A2AJ"

    style_of_cause = models.CharField(max_length=300, help_text="Case name, e.g. Smith v. Jones")
    neutral_citation = models.CharField(max_length=80, blank=True, help_text="e.g. 2008 SCC 8")
    reporter_citation = models.CharField(max_length=200, blank=True, help_text="e.g. [2008] 1 S.C.R. 157")
    court = models.CharField(max_length=160, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    jurisdiction = models.CharField(max_length=80, blank=True)
    url = models.CharField(
        max_length=500, blank=True, help_text="Official or CanLII address, kept as text; never fetched"
    )
    evidence_item = models.ForeignKey(
        EvidenceItem, null=True, blank=True, on_delete=models.PROTECT, related_name="authority_copies",
        help_text="Imported copy of the judgment, if any",
    )
    notes = models.TextField(blank=True, help_text="General notes, shared across all proceedings")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    canlii_db = models.CharField(max_length=40, blank=True, help_text="CanLII database code, e.g. onca")
    canlii_case_id = models.CharField(max_length=60, blank=True, help_text="CanLII case id, e.g. 2020onca123")
    decision_date = models.DateField(null=True, blank=True)
    docket_number = models.CharField(max_length=120, blank=True)
    language = models.CharField(max_length=2, blank=True, help_text="en or fr")
    is_synthetic = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["style_of_cause", "id"]
        verbose_name_plural = "authorities"
        constraints = [
            models.UniqueConstraint(
                fields=["neutral_citation"], condition=~Q(neutral_citation=""), name="uniq_authority_neutral_cite"
            ),
            models.UniqueConstraint(
                fields=["canlii_db", "canlii_case_id"], condition=~Q(canlii_case_id=""),
                name="uniq_authority_canlii_case",
            ),
        ]

    def __str__(self) -> str:
        return self.citation

    @property
    def citation(self) -> str:
        cite = ", ".join(c for c in (self.neutral_citation, self.reporter_citation) if c)
        return f"{self.style_of_cause}, {cite}" if cite else self.style_of_cause


class AuthorityNote(models.Model):
    """A note on an authority that belongs to one proceeding (case strategy stays in its case)."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="authority_notes")
    authority = models.ForeignKey(Authority, on_delete=models.CASCADE, related_name="case_notes")
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"Note on {self.authority.style_of_cause} ({self.proceeding_id})"


class AuthorityPinpoint(models.Model):
    class Kind(models.TextChoices):
        PARA = "para", "Paragraph"
        PAGE = "page", "Page"

    authority = models.ForeignKey(Authority, on_delete=models.CASCADE, related_name="pinpoints")
    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.PARA)
    start = models.CharField(max_length=20, help_text="First paragraph or page, as printed")
    end = models.CharField(max_length=20, blank=True, help_text="Last paragraph or page of a range")
    proposition = models.TextField(help_text="What the passage stands for, in the user's own words")
    quote = models.CharField(max_length=1000, blank=True, help_text="Optional short quotation")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="authority_pinpoints",
        help_text="Passage in the imported copy (must be on the authority's evidence item)",
    )
    verified_on = models.DateField(null=True, blank=True, help_text="When the pinpoint was checked against the text")
    treatment_checked_on = models.DateField(
        null=True, blank=True, help_text="When later treatment (appeals, citing cases) was last checked"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["authority", "id"]

    def __str__(self) -> str:
        return f"{self.authority.style_of_cause} {self.label}"

    @property
    def label(self) -> str:
        prefix = "para." if self.kind == self.Kind.PARA else "p."
        if self.end and self.end != self.start:
            prefix = "paras." if self.kind == self.Kind.PARA else "pp."
            return f"{prefix} {self.start}–{self.end}"
        return f"{prefix} {self.start}"


class PinpointUse(models.Model):
    """A pinpoint attached to an argument and/or a claim in one proceeding."""

    class Role(models.TextChoices):
        SUPPORTING = "supporting", "Supporting"
        ADVERSE = "adverse", "Adverse"
        LIMITING = "limiting", "Limiting"
        DISTINGUISHING = "distinguishing", "Distinguishing"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="pinpoint_uses")
    pinpoint = models.ForeignKey(AuthorityPinpoint, on_delete=models.CASCADE, related_name="uses")
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.CASCADE, related_name="pinpoint_uses"
    )
    argument = models.ForeignKey(
        "arguments.Argument", null=True, blank=True, on_delete=models.CASCADE, related_name="pinpoint_uses"
    )
    element = models.ForeignKey(
        "analysis.LegalElement", null=True, blank=True, on_delete=models.CASCADE, related_name="pinpoint_uses",
        help_text="Legal element this pinpoint governs; claim is then the element's claim",
    )
    inference = models.ForeignKey(
        "analysis.InferenceStep", null=True, blank=True, on_delete=models.CASCADE, related_name="pinpoint_uses",
        help_text="Reasoning step this pinpoint bears on (claim is then the step's claim, if any)",
    )
    role = models.CharField(max_length=15, choices=Role.choices, default=Role.SUPPORTING)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(claim__isnull=False) | Q(argument__isnull=False) | Q(inference__isnull=False),
                name="pinpoint_use_has_target",
            ),
            models.UniqueConstraint(
                fields=["pinpoint", "argument"], condition=Q(argument__isnull=False), name="uniq_pinpoint_argument"
            ),
            models.UniqueConstraint(
                fields=["pinpoint", "claim"],
                condition=Q(argument__isnull=True, element__isnull=True, inference__isnull=True),
                name="uniq_pinpoint_claim",
            ),
            models.UniqueConstraint(
                fields=["pinpoint", "inference"], condition=Q(inference__isnull=False), name="uniq_pinpoint_inference"
            ),
            models.UniqueConstraint(
                fields=["pinpoint", "element"], condition=Q(element__isnull=False), name="uniq_pinpoint_element"
            ),
        ]
