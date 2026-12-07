"""Proceedings, parties, pleadings, disputed claims and each party's position.

Pleading versions are immutable once filed: an amendment is a new version that
`supersedes` the earlier one, and paragraph rows are never renumbered in place,
so a link to an earlier filed paragraph keeps opening the exact text.
"""

from django.db import models


class Proceeding(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        STAYED = "stayed", "Stayed"
        CLOSED = "closed", "Closed"

    code = models.SlugField(max_length=20, unique=True, help_text="Short working code, e.g. C1")
    court_file_number = models.CharField(max_length=60)
    court = models.CharField(max_length=120)
    registry = models.CharField(max_length=60, blank=True)
    title = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    is_synthetic = models.BooleanField(
        default=False, help_text="Invented demo/test data; removable with seed_demo --reset"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["court", "court_file_number"], name="uniq_court_file_number"
            )
        ]

    def __str__(self) -> str:
        return f"{self.code} · {self.court_file_number}"


class Party(models.Model):
    """A person or organization. May appear in several proceedings, or only as a witness."""

    class Kind(models.TextChoices):
        PERSON = "person", "Person"
        ORGANIZATION = "organization", "Organization"

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=15, choices=Kind.choices)
    short_name = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def display_name(self) -> str:
        return self.short_name or self.name


class ProceedingParty(models.Model):
    """A party's role in one proceeding. A counterclaim gives the same party a second role."""

    class Role(models.TextChoices):
        PLAINTIFF = "plaintiff", "Plaintiff"
        DEFENDANT = "defendant", "Defendant"
        PLAINTIFF_BY_COUNTERCLAIM = "plaintiff_cc", "Plaintiff by counterclaim"
        DEFENDANT_BY_COUNTERCLAIM = "defendant_cc", "Defendant by counterclaim"
        THIRD_PARTY = "third_party", "Third party"
        PETITIONER = "petitioner", "Petitioner"
        RESPONDENT = "respondent", "Respondent"
        WITNESS = "witness", "Witness (non-party)"

    class Side(models.TextChoices):
        OURS = "ours", "Our side"
        OPPOSING = "opposing", "Opposing"
        NEUTRAL = "neutral", "Neutral"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="parties")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="roles")
    role = models.CharField(max_length=15, choices=Role.choices)
    side = models.CharField(max_length=10, choices=Side.choices)

    class Meta:
        ordering = ["proceeding", "role", "party__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "party", "role"], name="uniq_party_role_per_proceeding"
            )
        ]


class PleadingVersion(models.Model):
    class DocType(models.TextChoices):
        NOTICE_OF_CIVIL_CLAIM = "nocc", "Notice of civil claim"
        RESPONSE_TO_CIVIL_CLAIM = "response", "Response to civil claim"
        COUNTERCLAIM = "counterclaim", "Counterclaim"
        RESPONSE_TO_COUNTERCLAIM = "response_cc", "Response to counterclaim"
        REPLY = "reply", "Reply"
        PETITION = "petition", "Petition"
        RESPONSE_TO_PETITION = "response_petition", "Response to petition"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        FILED = "filed", "Filed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="pleadings")
    author = models.ForeignKey(
        ProceedingParty, on_delete=models.PROTECT, related_name="pleadings",
        help_text="The party (in this proceeding) who filed or drafted it",
    )
    doc_type = models.CharField(max_length=20, choices=DocType.choices)
    title = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.FILED)
    filed_on = models.DateField(null=True, blank=True)
    supersedes = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="superseded_by"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "filed_on", "id"]

    def __str__(self) -> str:
        return self.title

    @property
    def is_current(self) -> bool:
        return not hasattr(self, "superseded_by")


class PleadingParagraph(models.Model):
    """Exact text of one paragraph, under the label actually printed in that version."""

    version = models.ForeignKey(PleadingVersion, on_delete=models.PROTECT, related_name="paragraphs")
    label = models.CharField(max_length=20, help_text="Printed paragraph label, e.g. 12 or 12(a)")
    part = models.CharField(max_length=60, blank=True, help_text="e.g. Part 1: Statement of facts")
    order = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["version", "order"]
        constraints = [
            models.UniqueConstraint(fields=["version", "label"], name="uniq_paragraph_label"),
            models.UniqueConstraint(fields=["version", "order"], name="uniq_paragraph_order"),
        ]

    def __str__(self) -> str:
        return f"{self.version} ¶{self.label}"


class ClaimIssue(models.Model):
    """A disputed allegation or issue, with a stable case-local ID that survives amendments."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        AGREED = "agreed", "Agreed / admitted"
        WITHDRAWN = "withdrawn", "Withdrawn"
        DECIDED = "decided", "Decided"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="claims")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. A12")
    title = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    order = models.PositiveIntegerField(default=0)
    advanced_by = models.ForeignKey(
        ProceedingParty, on_delete=models.PROTECT, related_name="claims_advanced"
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["proceeding", "order", "local_id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_claim_local_id")
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.title}"


class ClaimParagraph(models.Model):
    """Links a claim to the pleading paragraph(s) where it is pleaded or answered.

    Old links are kept when a pleading is amended; a new row points to the
    amended paragraph so both the earlier and current wording stay reachable.
    """

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="paragraph_links")
    paragraph = models.ForeignKey(PleadingParagraph, on_delete=models.PROTECT, related_name="claim_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["claim", "paragraph"], name="uniq_claim_paragraph")
        ]


class Position(models.Model):
    """One party's response to a claim, citing the paragraph where they take it."""

    class Stance(models.TextChoices):
        ALLEGES = "alleges", "Alleges"
        ADMITS = "admits", "Admits"
        DENIES = "denies", "Denies"
        PARTLY = "partly", "Admits in part"
        NO_KNOWLEDGE = "no_knowledge", "Outside knowledge"
        NOT_ANSWERED = "not_answered", "Not answered"

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="positions")
    party = models.ForeignKey(ProceedingParty, on_delete=models.PROTECT, related_name="positions")
    stance = models.CharField(max_length=15, choices=Stance.choices)
    summary = models.TextField(blank=True)
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="positions"
    )

    class Meta:
        ordering = ["claim", "id"]
        constraints = [
            models.UniqueConstraint(fields=["claim", "party"], name="uniq_position_per_party")
        ]
