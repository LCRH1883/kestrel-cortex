"""Details around parties: identifiers and contact details, addresses, links between
people and organizations, party groups, and which parties a claim is brought by or against.

Imported by ``cases.models``; define models here with string references to avoid cycles.
"""

import re
import unicodedata

from django.db import models
from django.db.models import Q


def normalize_identifier(kind: str, value: str) -> str:
    """Comparable form of an identifier: digits for phones, lower case for emails and handles."""
    value = unicodedata.normalize("NFC", value or "").strip()
    if kind == PartyIdentifier.Kind.PHONE:
        digits = re.sub(r"\D", "", value)
        return ("+" + digits) if value.startswith("+") else digits
    if kind in (PartyIdentifier.Kind.EMAIL, PartyIdentifier.Kind.WEBSITE):
        return value.lower()
    return " ".join(value.casefold().split())


class PartyIdentifier(models.Model):
    """A name, handle or contact detail a person or organization is known by.

    Rows with ``is_contact`` are shown as contact details; all rows help match the
    party in imported messages and mail.
    """

    class Kind(models.TextChoices):
        NAME = "name", "Name"
        ALIAS = "alias", "Alias"
        PHONE = "phone", "Phone"
        EMAIL = "email", "Email"
        WEBSITE = "website", "Website"
        CHAT_NAME = "chat_name", "Chat name"
        TEAMS_ID = "teams_id", "Teams account"
        KAKAO_NAME = "kakao_name", "KakaoTalk name"
        OTHER = "other", "Other"

    class Label(models.TextChoices):
        NONE = "", "—"
        WORK = "work", "Work"
        HOME = "home", "Home"
        MOBILE = "mobile", "Mobile"
        OTHER = "other", "Other"

    class Source(models.TextChoices):
        MANUAL = "manual", "Entered by hand"
        CHAT = "chat", "Chat import"
        EMAIL = "email", "Email import"
        AI = "ai", "AI suggestion"
        DOCUMENT = "document", "From a document"

    party = models.ForeignKey("cases.Party", on_delete=models.CASCADE, related_name="identifiers")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    value = models.CharField(max_length=300)
    normalized = models.CharField(max_length=300, db_index=True, editable=False)
    label = models.CharField(max_length=10, choices=Label.choices, blank=True, default="")
    is_contact = models.BooleanField(default=False)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    verified = models.BooleanField(default=False)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["party", "kind", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["party", "kind", "normalized"], name="uniq_party_identifier"
            )
        ]

    def save(self, *args, **kwargs):
        self.normalized = normalize_identifier(self.kind, self.value)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.party} · {self.get_kind_display()}: {self.value}"


class PartyAddress(models.Model):
    """A postal address. With ``proceeding`` set it applies to that proceeding only
    (e.g. an address for service); without it, it follows the party everywhere."""

    class Kind(models.TextChoices):
        RESIDENTIAL = "residential", "Residential"
        BUSINESS = "business", "Business"
        REGISTERED_OFFICE = "registered", "Registered office"
        RECORDS_OFFICE = "records", "Records office"
        MAILING = "mailing", "Mailing"
        SERVICE = "service", "Address for service"
        OTHER = "other", "Other"

    party = models.ForeignKey("cases.Party", on_delete=models.CASCADE, related_name="addresses")
    proceeding = models.ForeignKey(
        "cases.Proceeding", null=True, blank=True, on_delete=models.CASCADE, related_name="party_addresses"
    )
    kind = models.CharField(max_length=12, choices=Kind.choices)
    line1 = models.CharField(max_length=200, blank=True)
    line2 = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    region = models.CharField(max_length=100, blank=True, help_text="Province or state")
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=100, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=200, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["party", "kind", "id"]

    def __str__(self) -> str:
        parts = [self.line1, self.city, self.region]
        return f"{self.get_kind_display()}: " + ", ".join(p for p in parts if p)


class PartyLink(models.Model):
    """A relationship between two people or organizations, e.g. director of a company.

    Read as: ``from_party`` is <kind> of ``to_party`` (R. Park is director of Acme)."""

    class Kind(models.TextChoices):
        DIRECTOR = "director", "Director of"
        OFFICER = "officer", "Officer of"
        EMPLOYEE = "employee", "Employee of"
        SHAREHOLDER = "shareholder", "Shareholder of"
        OWNER = "owner", "Owner of"
        PARTNER = "partner", "Partner in"
        PARENT = "parent", "Parent company of"
        SUBSIDIARY = "subsidiary", "Subsidiary of"
        AFFILIATE = "affiliate", "Affiliate of"
        AGENT = "agent", "Agent of"
        SPOUSE = "spouse", "Spouse or partner of"
        FAMILY = "family", "Family member of"
        OTHER = "other", "Connected to"

    from_party = models.ForeignKey("cases.Party", on_delete=models.CASCADE, related_name="links_out")
    to_party = models.ForeignKey("cases.Party", on_delete=models.CASCADE, related_name="links_in")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    description = models.CharField(max_length=200, blank=True, help_text="e.g. the exact title held")
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["from_party", "kind", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_party=models.F("to_party")), name="party_link_not_self"
            )
        ]

    def __str__(self) -> str:
        return f"{self.from_party} — {self.get_kind_display()} — {self.to_party}"


class PartyGroup(models.Model):
    """A named group of parties in one proceeding.

    Role groups (all plaintiffs, all defendants…) take their members from the parties'
    roles, so membership always follows the parties. Custom groups list members.
    """

    class Kind(models.TextChoices):
        ROLE = "role", "Everyone in a role"
        CUSTOM = "custom", "Custom"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="party_groups")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.CUSTOM)
    role = models.CharField(
        max_length=15, blank=True, help_text="For role groups: the ProceedingParty role"
    )
    name = models.CharField(max_length=200)
    defined_term = models.CharField(
        max_length=200, blank=True, help_text='As used in pleadings, e.g. "the Acme Defendants"'
    )
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children"
    )
    order = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "role"], condition=Q(kind="role"), name="uniq_role_group"
            ),
            models.CheckConstraint(
                condition=(Q(kind="role") & ~Q(role="")) | (Q(kind="custom") & Q(role="")),
                name="party_group_role_matches_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code} · {self.name}"


class PartyGroupMember(models.Model):
    group = models.ForeignKey(PartyGroup, on_delete=models.CASCADE, related_name="members")
    party = models.ForeignKey("cases.ProceedingParty", on_delete=models.CASCADE, related_name="group_memberships")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["group", "party"], name="uniq_party_group_member")
        ]


class ClaimParty(models.Model):
    """One selection on one side of a claim: a single party, or a whole group.

    Selecting a group means the group as a whole; its members are worked out when read,
    so a party added to the group later is included (and flagged as added later).
    """

    class Relation(models.TextChoices):
        ADVANCED_BY = "advanced_by", "Brought by"
        AGAINST = "against", "Against"

    claim = models.ForeignKey("cases.ClaimIssue", on_delete=models.CASCADE, related_name="party_links")
    relation = models.CharField(max_length=12, choices=Relation.choices)
    party = models.ForeignKey(
        "cases.ProceedingParty", null=True, blank=True, on_delete=models.PROTECT, related_name="claim_links"
    )
    group = models.ForeignKey(
        PartyGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="claim_links"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["claim", "relation", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(party__isnull=False) & Q(group__isnull=True))
                | (Q(party__isnull=True) & Q(group__isnull=False)),
                name="claim_party_one_target",
            ),
            models.UniqueConstraint(
                fields=["claim", "relation", "party"], condition=Q(party__isnull=False),
                name="uniq_claim_party",
            ),
            models.UniqueConstraint(
                fields=["claim", "relation", "group"], condition=Q(group__isnull=False),
                name="uniq_claim_group",
            ),
        ]
