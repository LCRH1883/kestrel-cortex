"""Proceedings, parties, pleadings, disputed claims and each party's position.

A proceeding (a case) needs only a label. Code, court, court file number and title are
optional and can be added later; the code is generated from the label when not given.

Pleading versions are immutable once filed: an amendment is a new version that
`supersedes` the earlier one, and paragraph rows are never renumbered in place,
so a link to an earlier filed paragraph keeps opening the exact text.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class InUseManager(models.Manager):
    """Cases not in the Trash. ``Proceeding.objects`` uses it, so every lookup by code leaves trashed cases out."""

    def get_queryset(self):
        return super().get_queryset().filter(trashed_at__isnull=True)


class Proceeding(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        STAYED = "stayed", "Stayed"
        CLOSED = "closed", "Closed"

    label = models.CharField(max_length=200, default="", db_default="", help_text="The user's name for the case")
    code = models.SlugField(
        max_length=20, unique=True, help_text="Short URL code, e.g. C1; generated from the label when not given"
    )
    # Also the Matter primary key. Migration 0013 maintains the database FK while older
    # apps and sync peers continue reading and writing this UUID as an ordinary field.
    storage_key = models.UUIDField(
        default=uuid.uuid4, editable=False, unique=True,
        help_text="Immutable vault directory key for this case's evidence storage",
    )
    court_file_number = models.CharField(max_length=60, blank=True)
    court = models.CharField(max_length=120, blank=True)
    registry = models.CharField(max_length=60, blank=True)
    title = models.CharField(max_length=300, blank=True, help_text="Official title (style of cause)")
    title_is_custom = models.BooleanField(
        default=True, db_default=True, help_text="False when the title is built from the parties"
    )
    notes = models.TextField(blank=True, default="", db_default="")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    is_synthetic = models.BooleanField(
        default=False, help_text="Invented demo/test data; removable with seed_demo --reset"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # In the Trash: hidden everywhere until restored or erased (``cases.trash``).
    trashed_at = models.DateTimeField(null=True, blank=True)
    trashed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    trash_reason = models.TextField(blank=True, default="", db_default="")
    # Where the case is on the All cases board (empty = no stage). Changes go to the activity log (``cases.stages``).
    stage = models.ForeignKey(
        "cases.CaseStage", null=True, blank=True, on_delete=models.SET_NULL, related_name="cases"
    )

    # ``objects`` (the default manager, so get_object_or_404 too) leaves trashed cases out; ``all_objects`` sees them.
    # Following a foreign key to a case uses Django's plain base manager, so it still reaches a trashed case.
    objects = InUseManager()
    all_objects = models.Manager()

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["court", "court_file_number"],
                condition=~Q(court_file_number=""),
                name="uniq_court_file_number",
            )
        ]

    def __str__(self) -> str:
        return f"{self.code} · {self.court_file_number}" if self.court_file_number else self.code

    @property
    def display_label(self) -> str:
        return self.label or self.title or self.code


class ProceedingCodeAlias(models.Model):
    """An earlier code of a proceeding, so links made before a rename keep opening it."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="code_aliases")
    code = models.SlugField(max_length=20, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.code} → {self.proceeding.code}"


class Party(models.Model):
    """A person or organization. May appear in several proceedings, or only as a witness."""

    class Kind(models.TextChoices):
        PERSON = "person", "Person"
        ORGANIZATION = "organization", "Organization"

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=15, choices=Kind.choices)
    short_name = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True, default="", db_default="", help_text="General notes that follow this person or organization")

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

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        NAMED = "named", "Named"
        ADDED_BY_AMENDMENT = "added", "Added by amendment"
        REMOVED = "removed", "Removed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="parties")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="roles")
    role = models.CharField(max_length=15, choices=Role.choices)
    side = models.CharField(max_length=10, choices=Side.choices)
    order = models.PositiveIntegerField(default=0, db_default=0, help_text="Order within the role in the title")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NAMED, db_default=Status.NAMED)
    added_on = models.DateField(null=True, blank=True)
    removed_on = models.DateField(null=True, blank=True)
    representative = models.CharField(
        max_length=200, blank=True, default="", db_default="", help_text="e.g. litigation guardian or other representative"
    )
    notes = models.TextField(blank=True, default="", db_default="", help_text="Notes about this party in this proceeding")
    # When the row was recorded (empty for rows recorded before this field existed). Used to flag a
    # party that joined a role group after a claim chose the group.
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        ordering = ["proceeding", "role", "order", "party__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "party", "role"], name="uniq_party_role_per_proceeding"
            )
        ]


class Joinder(models.TextChoices):
    """How several selected parties are joined on one side of a claim or remedy."""

    NOT_STATED = "not_stated", "Not stated"
    JOINTLY = "joint", "Jointly"
    SEVERALLY = "several", "Severally"
    JOINTLY_AND_SEVERALLY = "joint_several", "Jointly and severally"
    ALTERNATIVE = "alternative", "In the alternative"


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
        STRUCK = "struck", "Struck out"  # taken out by an amendment; kept so it can still be referred to
        DECIDED = "decided", "Decided"

    # No longer advanced: left out of automatic suggestions and of what an amendment still has to place.
    NOT_ADVANCED = frozenset({"withdrawn", "struck"})

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="claims")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. A12")
    title = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    order = models.PositiveIntegerField(default=0)
    advanced_by = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="claims_advanced",
        help_text="Lead party bringing the claim; the full selection is in ClaimParty",
    )
    advanced_joinder = models.CharField(
        max_length=16, choices=Joinder.choices, default=Joinder.NOT_STATED, db_default=Joinder.NOT_STATED
    )
    against_joinder = models.CharField(
        max_length=16, choices=Joinder.choices, default=Joinder.NOT_STATED, db_default=Joinder.NOT_STATED
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["proceeding", "order", "local_id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_claim_local_id")
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.title}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Keep the lead party in the claim's "brought by" selection.
        if self.advanced_by_id:
            from .party_models import ClaimParty

            ClaimParty.objects.get_or_create(
                claim=self, relation=ClaimParty.Relation.ADVANCED_BY, party_id=self.advanced_by_id
            )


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


# Party details, groups and claim-party selections live in their own module to keep files small.
from .party_models import (  # noqa: E402,F401
    ClaimParty,
    PartyAddress,
    PartyGroup,
    PartyGroupMember,
    PartyIdentifier,
    PartyLink,
)
from .link_models import ProceedingLink  # noqa: E402,F401
from .merge_models import PartyMerge, merged_ids, merged_into  # noqa: E402,F401
from .name_rejection_models import NameRejection, NameRejectionWithdrawal  # noqa: E402,F401
from .thing_models import EventThing, ProceedingThing, Thing, ThingMerge, merged_thing_ids  # noqa: E402,F401
from .stage_models import CaseStage  # noqa: E402,F401
from .membership_models import Membership  # noqa: E402,F401
