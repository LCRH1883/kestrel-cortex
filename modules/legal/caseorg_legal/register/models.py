"""Case document register, procedural events, and pleading-to-allegation workflow models.

Design invariants (BC Supreme Court Civil Filings & Case Workflow):
- Evidence files stay in core.documents (write-once Blob + Acquisition + UseGrant).
  DocumentFamily / DocumentFamilyVersion add court-register organization on top
  without copying bytes or bypassing documents.scope / review.policy.
- Official form numbers are stored as text (e.g. "33.01" vs "33.1").
- Court dates (filed, served, sworn, pronounced, entered) are recorded explicitly
  with their date_kind and never inferred from file upload timestamps.
- Correspondence attachments keep their link to the source email/correspondence
  EvidenceItem so a received pleading amendment or order stays connected to its
  delivery email and appears in the Court Process Timeline.
"""

import re

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import (
    ClaimIssue,
    PartyGroup,
    PleadingParagraph,
    PleadingVersion,
    Proceeding,
    ProceedingParty,
)
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem


class DocumentClass(models.IntegerChoices):
    PLEADINGS = 1, "Pleadings and originating documents"
    APPLICATIONS = 2, "Applications and hearing arrangements"
    EVIDENCE = 3, "Evidence and discovery"
    MANAGEMENT = 4, "Case management, service and registry"
    ARGUMENT = 5, "Written argument and legal authorities"
    RECORDS = 6, "Trial and hearing records"
    DECISIONS = 7, "Decisions, orders and directions"
    RESOLUTION = 8, "Resolution, costs and post-judgment"


class DocumentType(models.Model):
    """Data-driven document catalogue (8 classes, searchable aliases, text form numbers)."""

    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=200)
    home_class = models.PositiveSmallIntegerField(choices=DocumentClass.choices)
    form_number = models.CharField(
        max_length=20,
        blank=True,
        help_text="Official form number stored as text (e.g. '1', '33.01', '33.1')",
    )
    aliases = models.JSONField(default=list, blank=True)
    default_route = models.CharField(max_length=80, blank=True)
    is_pleading = models.BooleanField(default=False)
    is_application = models.BooleanField(default=False)
    is_order = models.BooleanField(default=False)
    is_custom = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=50)

    class Meta:
        ordering = ["home_class", "sort_order", "name"]

    def __str__(self) -> str:
        form = f" (Form {self.form_number})" if self.form_number else ""
        return f"{self.name}{form}"


class DocumentFamily(models.Model):
    """One logical court document or party branch inside a proceeding.

    A second defendant's Response to Civil Claim is its own family. Amendments,
    registry-stamped copies, redactions, and supplements live as versions inside
    the family (or linked via predecessor/related family).
    """

    class Branch(models.TextChoices):
        MAIN = "main", "Main action"
        COUNTERCLAIM = "counterclaim", "Counterclaim"
        THIRD_PARTY = "third_party", "Third-party claim"
        PETITION = "petition", "Petition"
        APPLICATION = "application", "Application"
        APPEAL = "appeal", "Appeal / review"
        OTHER = "other", "Other"

    class FiledBy(models.TextChoices):
        NOT_STATED = "", "Not stated"
        US = "us", "Us"
        OTHER = "other", "Another party"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="register_families")
    doc_type = models.ForeignKey(DocumentType, on_delete=models.PROTECT, related_name="families")
    home_class = models.PositiveSmallIntegerField(choices=DocumentClass.choices)
    display_label = models.CharField(max_length=300, help_text="Working label shown in the register")
    official_title = models.CharField(max_length=300, blank=True, help_text="Official court or statutory title")
    form_number_override = models.CharField(max_length=20, blank=True)
    party = models.ForeignKey(
        ProceedingParty,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_families",
        help_text="Party who filed, served, or authored this document family",
    )
    party_group = models.ForeignKey(
        PartyGroup,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_families",
        help_text="Optional party group (e.g. Defendants, Plaintiffs) who filed or authored this document",
    )
    filed_by = models.CharField(
        max_length=5, choices=FiledBy.choices, blank=True, default="", db_default="",
        help_text="Whether we or another party filed it; known before the parties are recorded",
    )
    branch = models.CharField(max_length=20, choices=Branch.choices, default=Branch.MAIN)
    related_family = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="related_children",
        help_text="Optional parent/target document (e.g. Response linked to Claim, or Order linked to Application)",
    )
    pleading_version = models.ForeignKey(
        PleadingVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_families",
        help_text="Optional bridge to legacy core PleadingVersion",
    )
    is_paper_only = models.BooleanField(default=False)
    short_name = models.CharField(max_length=80, blank=True, help_text="e.g. NOCC")
    other_names = models.JSONField(
        default=list, blank=True, help_text="Other names it is known by, e.g. its title before it was amended"
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["proceeding", "home_class", "id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.display_label}"


class DocumentFiler(models.Model):
    """One of several parties or groups that filed or authored a document family."""

    family = models.ForeignKey(DocumentFamily, on_delete=models.CASCADE, related_name="filer_links")
    party = models.ForeignKey(ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="filing_links")
    group = models.ForeignKey(PartyGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="filing_links")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(party__isnull=False, group__isnull=True) | Q(party__isnull=True, group__isnull=False),
                name="register_filer_one_target",
            ),
            models.UniqueConstraint(fields=["family", "party"], name="register_unique_filer_party"),
            models.UniqueConstraint(fields=["family", "group"], name="register_unique_filer_group"),
        ]


class DocumentFamilyVersion(models.Model):
    """One version, copy, amendment, supplement, or proposed draft within a DocumentFamily."""

    class Role(models.TextChoices):
        PRIMARY_TEXT = "primary_text", "Primary document"
        FILED_COPY = "filed_copy", "Filed copy"
        STAMPED_COPY = "stamped_copy", "Registry-stamped copy"
        REDACTION = "redaction", "Redacted copy"
        AMENDED = "amended", "Amended document"
        SUPPLEMENT = "supplement", "Supplement"
        CORRECTION = "correction", "Correction"
        PROPOSED = "proposed", "Proposed draft"
        DRAFT_LETTER = "draft_letter", "Draft letter"
        SIGNED_COPY = "signed_copy", "Signed copy"
        BETTER_SCAN = "better_scan", "Improved scan / OCR copy"

    class DateKind(models.TextChoices):
        FILED = "filed", "Filed"
        SERVED = "served", "Served"
        SWORN = "sworn", "Sworn / affirmed"
        SENT = "sent", "Sent"
        SIGNED = "signed", "Signed"
        RECEIVED = "received", "Received"
        ISSUED = "issued", "Issued"
        PRONOUNCED = "pronounced", "Pronounced"
        ENTERED = "entered", "Entered"
        DATED = "dated", "Dated"
        UNKNOWN = "unknown", "Filing date unknown"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PROPOSED = "proposed", "Proposed"
        ACTIVE = "active", "Current"
        SUPERSEDED = "superseded", "Superseded"
        HISTORICAL = "historical", "Historical"
        RETURNED = "returned", "Returned by registry"
        WITHDRAWN = "withdrawn", "Withdrawn"

    family = models.ForeignKey(DocumentFamily, on_delete=models.CASCADE, related_name="versions")
    version_number = models.PositiveIntegerField()
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.PRIMARY_TEXT)
    predecessor = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="successors"
    )
    document_version = models.ForeignKey(
        DocumentVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_entries",
        help_text="Null for paper-only entries without a digital file yet",
    )
    acquisition = models.ForeignKey(
        Acquisition,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_entries",
    )
    source_correspondence = models.ForeignKey(
        EvidenceItem,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="delivered_register_versions",
        help_text="Email or correspondence item that delivered this document or attachment",
    )
    pleading_version = models.ForeignKey(
        PleadingVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="register_versions",
    )
    meaningful_date = models.DateField(null=True, blank=True)
    date_kind = models.CharField(max_length=15, choices=DateKind.choices, default=DateKind.UNKNOWN)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.ACTIVE)
    is_current = models.BooleanField(default=True)
    history_unknown = models.BooleanField(
        default=False, help_text="Set on backfilled legacy imports whose procedural history has not been reviewed"
    )
    summary = models.CharField(max_length=300, blank=True)
    title = models.CharField(
        max_length=300, blank=True, help_text="The title printed on this version; blank when it was not recorded"
    )
    paragraph_styles = models.JSONField(
        default=dict,
        blank=True,
        help_text='Numbering style per Part: {"Part 1": {"main": "1", "sub": "(a)", "subsub": "(i)", "restart": true}}',
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["family", "version_number", "id"]
        constraints = [
            models.UniqueConstraint(fields=["family", "version_number"], name="uniq_register_family_version")
        ]

    def __str__(self) -> str:
        return f"{self.family.display_label} v{self.version_number} ({self.get_role_display()})"


class VersionFile(models.Model):
    """Another file of a version besides its main one: the Word source, a blackline, the stamped filed copy..."""

    class Kind(models.TextChoices):
        FILED_COPY = "filed_copy", "Filed copy"
        STAMPED_COPY = "stamped_copy", "Registry-stamped copy"
        WORD_SOURCE = "word_source", "Word source"
        BLACKLINE = "blackline", "Changes marked (blackline)"
        EXHIBIT = "exhibit", "Exhibit or schedule"
        OTHER = "other", "Other"

    # The court's copies of a version on the record can't be replaced or deleted.
    COURT_COPIES = (Kind.FILED_COPY, Kind.STAMPED_COPY)

    family_version = models.ForeignKey(DocumentFamilyVersion, on_delete=models.CASCADE, related_name="files")
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="register_version_files")
    kind = models.CharField(max_length=15, choices=Kind.choices, default=Kind.OTHER)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["family_version", "created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["family_version", "evidence_item"], name="uniq_register_version_file")
        ]

    def __str__(self) -> str:
        return f"{self.family_version} file {self.evidence_item_id} ({self.kind})"


class DocumentDraft(models.Model):
    """A working draft kept with a court document, beside the version it leads to or came from. Never filed.
    Its saves are the versions of its evidence item (Replace file adds one)."""

    family = models.ForeignKey(DocumentFamily, on_delete=models.CASCADE, related_name="drafts")
    beside_version = models.ForeignKey(
        DocumentFamilyVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="drafts"
    )
    title = models.CharField(max_length=300)
    evidence_item = models.ForeignKey(EvidenceItem, on_delete=models.PROTECT, related_name="register_drafts")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["family", "-created_at", "-id"]

    def __str__(self) -> str:
        return f"Draft {self.title}"


class DeletedPleading(models.Model):
    """A pleading whose court document was deleted: the register no longer mirrors it (``sync_existing_pleadings``)."""

    pleading_version = models.OneToOneField(PleadingVersion, on_delete=models.CASCADE, related_name="+")
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    deleted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Deleted pleading {self.pleading_version_id}"


class ProceduralEvent(models.Model):
    """A dated court step: filing, service, registry return, hearing, pronouncement, entry, or correspondence step."""

    class Kind(models.TextChoices):
        FILED = "filed", "Filed"
        FILING_RETURNED = "filing_returned", "Filing returned / rejected"
        SERVED = "served", "Served"
        SWORN = "sworn", "Sworn / affirmed"
        RECEIVED = "received", "Received (correspondence / delivery)"
        ISSUED = "issued", "Issued"
        HEARD = "heard", "Hearing / appearance"
        ADJOURNED = "adjourned", "Adjourned / reset"
        PRONOUNCED = "pronounced", "Pronounced"
        ENTERED = "entered", "Order entered"
        AMENDED_ORALLY = "amended_orally", "Oral amendment granted"
        STRUCK_IN_PART = "struck_in_part", "Struck out in part"
        STRUCK_OUT = "struck_out", "Struck out"
        WITHDRAWN = "withdrawn", "Withdrawn or discontinued"
        REPLACED = "replaced", "Replaced by another document"
        REINSTATED = "reinstated", "Put back in force"
        COMPLIED = "complied", "Compliance / production"
        DIRECTION = "direction", "Court direction"
        NOTE = "note", "Procedural note"

    class Certainty(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        PROVISIONAL = "provisional", "Provisional"
        UNKNOWN = "unknown", "Date unknown"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="procedural_events")
    family = models.ForeignKey(
        DocumentFamily,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="events",
    )
    family_version = models.ForeignKey(
        DocumentFamilyVersion,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="events",
    )
    event_kind = models.CharField(max_length=20, choices=Kind.choices)
    replaced_by = models.ForeignKey(
        DocumentFamily,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="replacement_events",
        help_text="The document that took this one's place, e.g. a consolidated claim",
    )
    actor = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="procedural_events"
    )
    actor_label = models.CharField(max_length=160, blank=True)
    event_date = models.DateField(null=True, blank=True)
    event_time = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, blank=True, default="America/Vancouver")
    certainty = models.CharField(max_length=15, choices=Certainty.choices, default=Certainty.CONFIRMED)
    title = models.CharField(max_length=300)
    notes = models.TextField(blank=True)
    proof_version = models.ForeignKey(
        DocumentVersion,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="procedural_event_proofs",
        help_text="Receipt, affidavit of service, stamp, or transcript proving this step",
    )
    source_correspondence = models.ForeignKey(
        EvidenceItem,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="procedural_events",
        help_text="Optional correspondence message associated with this procedural step",
    )
    claim = models.ForeignKey(
        ClaimIssue,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="procedural_events",
        help_text="Optional specific claim affected by this court step",
    )
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [models.F("event_date").asc(nulls_last=True), "event_time", "id"]

    def __str__(self) -> str:
        return f"{self.proceeding.code} {self.get_event_kind_display()} {self.event_date or 'undated'}"


class ProceduralRecipient(models.Model):
    """Per-recipient delivery/service detail for a ProceduralEvent."""

    class Method(models.TextChoices):
        PERSONAL = "personal", "Personal service"
        ORDINARY = "ordinary", "Ordinary service"
        EMAIL = "email", "Email service"
        CSO = "cso", "CSO / e-filing"
        MAIL = "mail", "Mail"
        FAX = "fax", "Fax"
        OTHER = "other", "Other"

    event = models.ForeignKey(ProceduralEvent, on_delete=models.CASCADE, related_name="recipients")
    party = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="received_service"
    )
    recipient_name = models.CharField(max_length=200)
    method = models.CharField(max_length=15, choices=Method.choices, default=Method.EMAIL)
    served_on = models.DateField(null=True, blank=True)
    proof_version = models.ForeignKey(
        DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="service_recipient_proofs"
    )
    acknowledged = models.BooleanField(default=False)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["event", "id"]


class ParagraphAnchor(models.Model):
    """Structured paragraph inside a registered pleading/response version, optionally pinned to an Anchor/PDF page."""

    class Kind(models.TextChoices):
        PARAGRAPH = "paragraph", "Paragraph"
        HEADING = "heading", "Heading (no number)"

    family_version = models.ForeignKey(DocumentFamilyVersion, on_delete=models.CASCADE, related_name="paragraphs")
    pleading_paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="register_anchors"
    )
    part = models.CharField(max_length=80, blank=True, help_text="e.g. Part 1: Statement of Facts")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PARAGRAPH)
    level = models.PositiveSmallIntegerField(default=0, help_text="0 main paragraph, 1 sub-paragraph, 2 sub-sub")
    label = models.CharField(max_length=30, blank=True, help_text="Paragraph label, e.g. 7(a)(ii); blank for headings")
    label_pinned = models.BooleanField(
        default=False, help_text="Set by hand: kept when renumbering, and the paragraphs after it count on from it"
    )
    source_label = models.CharField(
        max_length=30, blank=True, help_text="The label as printed in the document, when it could be read"
    )
    order = models.PositiveIntegerField(default=0)
    text = models.TextField(help_text="Printed text as extracted or transcribed")
    corrected_text = models.TextField(blank=True, help_text="Separately identified transcription correction")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="register_paragraphs"
    )
    page = models.PositiveIntegerField(null=True, blank=True, help_text="PDF page the paragraph starts on")
    page_end = models.PositiveIntegerField(null=True, blank=True, help_text="PDF page it ends on, when it runs over")
    page_manual = models.BooleanField(default=False, help_text="Page corrected by hand; not recalculated")
    source_offset = models.PositiveIntegerField(
        null=True, blank=True, help_text="Where the paragraph starts in its page's stored text (code points)"
    )
    page_spans = models.JSONField(
        default=list, blank=True, help_text="[[offset in text, PDF page], …]: where each page's part of the text begins"
    )
    marks = models.JSONField(
        null=True, blank=True,
        help_text=(
            'Struck-out (removed) and underlined (added) text: {"struck": [[start, end], …], "underlined": […], '
            '"old_label": "6", "label_added": true, "manual": true}. Offsets are code points into `text`. '
            "Null: not worked out yet. Read from the PDF unless `manual` says a person set it."
        ),
    )
    left_out = models.BooleanField(
        default=False, db_default=False,
        help_text="Kept in the list but not part of the pleading's content (a title page, a backsheet): "
        "not searched, counted, compared or offered for answers",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["family_version", "order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["family_version", "part", "label"],
                condition=models.Q(kind="paragraph"),
                name="uniq_register_paragraph_locator_v2",
            )
        ]

    def __str__(self) -> str:
        prefix = f"{self.part} " if self.part else ""
        return f"{prefix}¶{self.label}"

    @property
    def effective_text(self) -> str:
        """What the paragraph says now: a correction if there is one, else the printed text without
        what was struck out. Use this for meaning (search, comparison); `text` stays as printed."""
        if self.corrected_text:
            return self.corrected_text
        struck = (self.marks or {}).get("struck") or []
        if not struck:
            return self.text
        chars = list(self.text)
        for start, end in struck:
            for i in range(max(0, start), min(len(chars), end)):
                if chars[i] != "\n":  # a wrapped strike must not join the remaining words
                    chars[i] = ""
        kept = "".join(chars)
        return "\n".join(line for line in (re.sub(r"[ \t]+", " ", ln).strip() for ln in kept.split("\n")) if line)


class ParagraphClaimLink(models.Model):
    """Many-to-many link between a pleading paragraph and a ClaimIssue (one paragraph may support multiple claims)."""

    class Role(models.TextChoices):
        MATERIAL_FACT = "material_fact", "Material fact"
        RELIEF = "relief", "Relief sought"
        LEGAL_BASIS = "legal_basis", "Legal basis"
        RESPONSE = "response", "Response / position"
        BACKGROUND = "background", "Background"

    paragraph = models.ForeignKey(ParagraphAnchor, on_delete=models.CASCADE, related_name="claim_links")
    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="register_paragraph_links")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.MATERIAL_FACT)
    note = models.CharField(max_length=300, blank=True)
    carried_by = models.ForeignKey(
        "register.ParagraphMapping", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="The confirmed comparison that added this row, if one did",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["paragraph", "id"]
        constraints = [
            models.UniqueConstraint(fields=["paragraph", "claim"], name="uniq_register_para_claim")
        ]


class ResponseMatch(models.Model):
    """Matches a responding party's answer (express, deemed under rule, or unreviewed) to a source paragraph."""

    class Stance(models.TextChoices):
        ADMITS = "admits", "Admits"
        DENIES = "denies", "Denies"
        PARTLY = "partly", "Admits in part / qualified"
        NO_KNOWLEDGE = "no_knowledge", "Outside knowledge"
        CONSENTS = "consents", "Consents (relief)"
        OPPOSES = "opposes", "Opposes (relief)"
        NO_POSITION = "no_position", "No position (relief)"

    class BasisKind(models.TextChoices):
        EXPRESS = "express", "Party expressly said"
        DEEMED_RULE = "deemed_rule", "Rule-based position reviewed"
        UNREVIEWED = "unreviewed", "Matching not reviewed"
        NOT_LOCATED = "not_located", "Response not located"

    source_paragraph = models.ForeignKey(
        ParagraphAnchor, on_delete=models.CASCADE, related_name="response_matches"
    )
    responding_paragraph = models.ForeignKey(
        ParagraphAnchor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="answered_paragraphs",
    )
    responding_party = models.ForeignKey(
        ProceedingParty, on_delete=models.PROTECT, related_name="register_response_matches"
    )
    target_claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="register_response_matches"
    )
    stance = models.CharField(max_length=15, choices=Stance.choices)
    basis_kind = models.CharField(max_length=15, choices=BasisKind.choices, default=BasisKind.EXPRESS)
    rule_reference = models.CharField(max_length=80, blank=True, help_text="e.g. Rule 3-3(8) or Rule 6-1(5)")
    qualification_text = models.TextField(blank=True)
    summary = models.TextField(blank=True)
    carried_by = models.ForeignKey(
        "register.ParagraphMapping", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="The confirmed comparison that copied this answer from the earlier version, if one did",
    )
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source_paragraph", "responding_party", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_paragraph", "responding_party"], name="uniq_response_match_para_party"
            )
        ]


class ParagraphMapping(models.Model):
    """Maps paragraphs between two versions of a DocumentFamily during amendment comparison."""

    class Kind(models.TextChoices):
        UNCHANGED = "unchanged", "Unchanged"
        RENUMBERED = "renumbered", "Renumbered"
        CHANGED = "changed", "Changed"
        ADDED = "added", "Added"
        REMOVED = "removed", "Removed"
        SPLIT = "split", "Split"
        MERGED = "merged", "Merged"
        UNCERTAIN = "uncertain", "Uncertain"

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        CONFIRMED = "confirmed", "Confirmed"
        DISMISSED = "dismissed", "Dismissed"

    family = models.ForeignKey(DocumentFamily, on_delete=models.CASCADE, related_name="paragraph_mappings")
    from_version = models.ForeignKey(
        DocumentFamilyVersion, on_delete=models.CASCADE, related_name="outgoing_mappings"
    )
    to_version = models.ForeignKey(
        DocumentFamilyVersion, on_delete=models.CASCADE, related_name="incoming_mappings"
    )
    old_paragraph = models.ForeignKey(
        ParagraphAnchor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="outgoing_mappings",
    )
    new_paragraph = models.ForeignKey(
        ParagraphAnchor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="incoming_mappings",
    )
    kind = models.CharField(max_length=15, choices=Kind.choices)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PROPOSED)
    carry_links = models.BooleanField(default=True)
    summary = models.TextField(blank=True)
    outcome = models.JSONField(
        default=dict, db_default={}, blank=True,
        help_text="What confirming did, for undo: {undoable, removed_disposition, withdrawn: {claim ID: earlier status}}",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["from_version", "to_version", "id"]

    def __str__(self) -> str:
        old_lbl = f"¶{self.old_paragraph.label}" if self.old_paragraph_id else "—"
        new_lbl = f"¶{self.new_paragraph.label}" if self.new_paragraph_id else "—"
        return f"{self.family.display_label} {old_lbl} -> {new_lbl} ({self.kind})"


class ReviewQueueItem(models.Model):
    """Actionable follow-up item generated by amendments, prior responses, or procedural gaps."""

    class Category(models.TextChoices):
        ALLEGATION = "allegation", "Allegation / claim"
        RESPONSE = "response", "Prior response"
        DRAFT = "draft", "Draft"
        APPLICATION = "application", "Application"
        BINDER = "binder", "Binder"
        TASK = "task", "Task"
        UNDATED = "undated", "Undated document"
        ORAL_AMENDMENT = "oral_amendment", "Oral amendment"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CONFIRMED = "confirmed", "Confirmed"
        RELINKED = "relinked", "Relinked"
        RETAINED_HISTORICAL = "retained_historical", "Retained as historical"
        DEFERRED = "deferred", "Deferred"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="review_queue_items")
    family = models.ForeignKey(
        DocumentFamily, null=True, blank=True, on_delete=models.CASCADE, related_name="review_items"
    )
    from_version = models.ForeignKey(
        DocumentFamilyVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    to_version = models.ForeignKey(
        DocumentFamilyVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    mapping = models.ForeignKey(
        ParagraphMapping, null=True, blank=True, on_delete=models.SET_NULL, related_name="review_items"
    )
    category = models.CharField(max_length=20, choices=Category.choices)
    title = models.CharField(max_length=240)
    detail = models.TextField(blank=True)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.OPEN)
    resolution_note = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"[{self.category}] {self.title} ({self.status})"


from .amendment_models import ParagraphFactLink  # noqa: E402, F401
from .correspondence_models import (  # noqa: E402, F401
    CorrespondenceClassification,
    CorrespondenceEntry,
    CorrespondenceEntryVersion,
    DeliveryMethod,
    LetterTemplate,
)

from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity, NotARequest  # noqa: E402, F401
