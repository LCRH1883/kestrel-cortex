"""Services for proceedings and their parties: generated codes, code aliases, party groups,
and working out which parties a group- or party-selection covers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import transaction
from django.dispatch import Signal
from django.utils.text import slugify

from .models import (
    ClaimIssue,
    ClaimParty,
    PartyGroup,
    PartyGroupMember,
    Proceeding,
    ProceedingCodeAlias,
    ProceedingParty,
)
from .roles import counted, standing

membership_changed = Signal()

CODE_MAX = 20

# Witnesses are recorded with the other people of a case (a product module's case roles), not as parties to the
# claim. The role stays so rows recorded before the move still read, but no new party row takes it, and party lists
# leave those rows out (the person is listed with the people of the case instead).
NOT_A_PARTY_ROLES = frozenset({ProceedingParty.Role.WITNESS})
PARTY_ROLES = [r for r in ProceedingParty.Role.values if r not in NOT_A_PARTY_ROLES]
WITNESS_MOVED = "Witnesses are recorded under People in the case, not as parties to the claim."
CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _code_taken(code: str, *, exclude_pk: int | None = None) -> bool:
    qs = Proceeding.all_objects.filter(code__iexact=code)  # a trashed case keeps its code
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    alias = ProceedingCodeAlias.objects.filter(code__iexact=code)
    if exclude_pk:
        alias = alias.exclude(proceeding_id=exclude_pk)
    return qs.exists() or alias.exists()


def _whole_words(slug: str, limit: int) -> str:
    """Shorten a slug to ``limit`` without cutting a word ("riverstone-kitchen-d" → "riverstone-kitchen")."""
    if len(slug) <= limit:
        return slug.strip("-")
    cut = slug[:limit]
    if slug[limit] != "-" and "-" in cut:
        cut = cut[: cut.rindex("-")]
    return cut.strip("-")


def generate_code(label: str) -> str:
    """A free URL code made from the label, e.g. "Acme dispute" → "acme-dispute", "acme-dispute-2"."""
    base = _whole_words(slugify(label), CODE_MAX) or "case"
    if not _code_taken(base):
        return base
    for n in range(2, 10_000):
        suffix = f"-{n}"
        candidate = _whole_words(base, CODE_MAX - len(suffix)) + suffix
        if not _code_taken(candidate):
            return candidate
    raise RuntimeError("No free code for this label.")


def code_available(code: str, *, for_proceeding: Proceeding | None = None) -> bool:
    return not _code_taken(code, exclude_pk=for_proceeding.pk if for_proceeding else None)


def resolve_proceeding(code: str) -> Proceeding | None:
    """The proceeding with this code, or the one that used to have it."""
    found = Proceeding.objects.filter(code=code).first()
    if found:
        return found
    alias = ProceedingCodeAlias.objects.select_related("proceeding").filter(code=code).first()
    return alias.proceeding if alias and alias.proceeding.trashed_at is None else None


@transaction.atomic
def rename_code(proceeding: Proceeding, new_code: str) -> None:
    """Change a proceeding's code, keeping the old one as an alias. Caller checks availability."""
    old = proceeding.code
    if new_code == old:
        return
    # Taking back an earlier code of the same proceeding: drop that alias first.
    ProceedingCodeAlias.objects.filter(proceeding=proceeding, code__iexact=new_code).delete()
    ProceedingCodeAlias.objects.get_or_create(proceeding=proceeding, code=old)
    proceeding.code = new_code
    proceeding.save(update_fields=["code"])


# --- groups --------------------------------------------------------------------------------

ROLE_GROUP_NAMES = {
    ProceedingParty.Role.PLAINTIFF: "Plaintiffs",
    ProceedingParty.Role.DEFENDANT: "Defendants",
    ProceedingParty.Role.PLAINTIFF_BY_COUNTERCLAIM: "Plaintiffs by counterclaim",
    ProceedingParty.Role.DEFENDANT_BY_COUNTERCLAIM: "Defendants by counterclaim",
    ProceedingParty.Role.THIRD_PARTY: "Third parties",
    ProceedingParty.Role.PETITIONER: "Petitioners",
    ProceedingParty.Role.RESPONDENT: "Respondents",
    ProceedingParty.Role.WITNESS: "Witnesses",
}


def role_group(proceeding: Proceeding, role: str) -> PartyGroup:
    """The stored group for everyone in a role, created the first time it is needed."""
    if role not in ProceedingParty.Role.values:
        raise ValueError(f"Unknown role: {role}")
    group, _ = PartyGroup.objects.get_or_create(
        proceeding=proceeding,
        kind=PartyGroup.Kind.ROLE,
        role=role,
        defaults={"name": ROLE_GROUP_NAMES.get(role, role), "defined_term": f"the {ROLE_GROUP_NAMES.get(role, role)}"},
    )
    return group


def group_members(group: PartyGroup, *, as_recorded: bool = False) -> list[ProceedingParty]:
    """Current members. Role groups follow the parties' roles; removed parties are left out, and someone whose records
    were merged is there once (``roles``; not with ``as_recorded``)."""
    if group.kind == PartyGroup.Kind.ROLE:
        qs = ProceedingParty.objects.filter(proceeding_id=group.proceeding_id, role=group.role)
    else:
        qs = ProceedingParty.objects.filter(group_memberships__group=group)
    members = (qs.exclude(status=ProceedingParty.Status.REMOVED).select_related("party")
               .order_by("role", "order", "party__name"))
    return list(members) if as_recorded else standing(members)


def groups_covering(party: ProceedingParty) -> set[int]:
    """Ids of the case's groups whose current members include this party."""
    return {
        g.id
        for g in PartyGroup.objects.filter(proceeding_id=party.proceeding_id)
        if any(m.id == party.id for m in group_members(g))
    }


def add_group_member(group: PartyGroup, party: ProceedingParty) -> PartyGroupMember:
    if group.kind != PartyGroup.Kind.CUSTOM:
        raise ValueError("Members of a role group follow the parties' roles.")
    if party.proceeding_id != group.proceeding_id:
        raise ValueError("That party is not in this proceeding.")
    member, _ = PartyGroupMember.objects.get_or_create(group=group, party=party)
    return member


# --- claim selections ---------------------------------------------------------------------


@dataclass(frozen=True)
class CoveredParty:
    party: ProceedingParty
    via_group: PartyGroup | None  # None when chosen on its own
    added_after_selection: bool  # joined the group after the claim chose the group


def covered_parties(claim: ClaimIssue, relation: str) -> list[CoveredParty]:
    """Every party one side of a claim covers, with groups expanded to their current members."""
    return covered_by_links(claim.party_links.filter(relation=relation))


def covered_by_links(links_qs, *, as_recorded: bool = False) -> list[CoveredParty]:
    """Every party a set of selection rows covers (claim, relief…), groups expanded to current members.

    Rows need ``party``, ``group`` and ``created_at``. A party chosen both on its own and through a
    group is listed once, as chosen on its own. So is someone whose records were merged, as the kept person
    (``roles``); ``as_recorded`` gives the rows as they were chosen, for code that writes them back.
    """
    out: dict[int, CoveredParty] = {}
    links = list(links_qs.select_related("party__party", "group"))
    chosen = [link.party for link in links if link.party_id]
    for party in chosen if as_recorded else standing(chosen):
        out[party.id] = CoveredParty(party, None, False)
    for link in links:
        if not link.group_id:
            continue
        for member in group_members(link.group, as_recorded=as_recorded):
            if member.id in out:
                continue
            out[member.id] = CoveredParty(member, link.group, _joined_after(link, member))
    return list(out.values())


def _joined_after(link, member: ProceedingParty) -> bool:
    """Whether a member joined the link's group after the link chose the group."""
    if link.created_at is None:  # selected before selections were dated
        return False
    if link.group.kind == PartyGroup.Kind.CUSTOM:
        gm = PartyGroupMember.objects.filter(group=link.group, party=member).first()
        return bool(gm and gm.created_at > link.created_at)
    if member.created_at:
        return member.created_at > link.created_at
    return bool(member.added_on and member.added_on > link.created_at.date())


@transaction.atomic
def set_claim_selection(
    claim: ClaimIssue, relation: str, *, party_ids: list[int], group_ids: list[int]
) -> None:
    """Replace one side of a claim's selection. Unchanged rows are kept, so their dates stay."""
    if relation not in ClaimParty.Relation.values:
        raise ValueError(f"Unknown relation: {relation}")
    parties = replace_selection(
        claim.party_links.filter(relation=relation),
        lambda **target: ClaimParty(claim=claim, relation=relation, **target),
        proceeding_id=claim.proceeding_id,
        party_ids=party_ids,
        group_ids=group_ids,
        on_change=lambda: membership_changed.send(sender=ClaimParty, claim_id=claim.pk),
    )
    if relation == ClaimParty.Relation.ADVANCED_BY and claim.advanced_by_id not in parties:
        # The lead party is the first individual chosen, or none.
        claim.advanced_by_id = min(parties) if parties else None
        ClaimIssue.objects.filter(pk=claim.pk).update(advanced_by_id=claim.advanced_by_id)


def replace_selection(current, make, *, proceeding_id: int, party_ids: list[int], group_ids: list[int],
                      on_change=None) -> set[int]:
    """Make the rows in ``current`` select exactly these parties and groups of one proceeding.

    ``make(party_id=…)`` or ``make(group_id=…)`` builds a new unsaved row. Unchanged rows are kept,
    so their dates stay. Returns the chosen party ids.
    """
    parties = set(
        ProceedingParty.objects.filter(proceeding_id=proceeding_id, id__in=party_ids).values_list("id", flat=True)
    )
    groups = set(PartyGroup.objects.filter(proceeding_id=proceeding_id, id__in=group_ids).values_list("id", flat=True))
    if len(parties) != len(set(party_ids)) or len(groups) != len(set(group_ids)):
        raise ValueError("Every party and group must belong to this proceeding.")
    removed_parties, _ = current.exclude(party_id__in=parties).filter(party__isnull=False).delete()
    removed_groups, _ = current.exclude(group_id__in=groups).filter(group__isnull=False).delete()
    have_p = set(current.filter(party__isnull=False).values_list("party_id", flat=True))
    have_g = set(current.filter(group__isnull=False).values_list("group_id", flat=True))
    rows = [make(party_id=pid) for pid in parties - have_p] + [make(group_id=gid) for gid in groups - have_g]
    if rows:
        type(rows[0]).objects.bulk_create(rows)
    if on_change is not None and (rows or removed_parties or removed_groups):
        on_change()
    return parties


# --- title ---------------------------------------------------------------------------------


def _names(parties: list[ProceedingParty]) -> str:
    names = [p.party.name for p in parties]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def title_from_parties(proceeding: Proceeding) -> str:
    """A short style of cause from the current parties, e.g. "Smith and Lee v. Acme Holdings Ltd."."""
    active = list(
        counted(proceeding.parties.exclude(status=ProceedingParty.Status.REMOVED))
        .select_related("party")
        .order_by("order", "party__name")
    )
    R = ProceedingParty.Role
    for left, right in ((R.PLAINTIFF, R.DEFENDANT), (R.PETITIONER, R.RESPONDENT)):
        a = [p for p in active if p.role == left]
        b = [p for p in active if p.role == right]
        if a or b:
            return f"{_names(a) or '—'} v. {_names(b) or '—'}"
    return ""


def refresh_title(proceeding: Proceeding) -> None:
    """Rebuild the title from the parties when it isn't typed by the user."""
    if proceeding.title_is_custom:
        return
    title = title_from_parties(proceeding)[:300]
    if title != proceeding.title:
        proceeding.title = title
        proceeding.save(update_fields=["title"])


# --- duplicates ----------------------------------------------------------------------------

_SUFFIXES = re.compile(r"\b(ltd|limited|inc|incorporated|corp|corporation|co|llp|llc|ulc)\b\.?", re.I)


def _name_key(name: str) -> str:
    key = _SUFFIXES.sub("", name.casefold())
    return " ".join(re.sub(r"[^\w\s]", " ", key).split())


def name_key(name: str) -> str:
    """Comparable form of a name (case, punctuation and company suffixes ignored)."""
    return _name_key(name)


def similar_parties(
    name: str,
    *,
    kind: str | None = None,
    limit: int = 8,
    proceeding: Proceeding | None = None,
):
    """People and organizations whose name (or a recorded name or alias) is close to ``name``.

    Exact matches (ignoring case, punctuation and company suffixes) come first, then close spellings.
    Used to ask "use the existing person?" instead of silently reusing or duplicating one.
    When ``proceeding`` is given, only people already in that proceeding are considered so each case
    stays independent unless the user explicitly opts to link across cases.
    """
    from difflib import SequenceMatcher

    from . import case_people
    from .models import Party, PartyIdentifier, merged_ids

    key = _name_key(name)
    if not key:
        return []
    scored: dict[int, tuple[float, Party]] = {}

    live = Party.objects.exclude(id__in=merged_ids())
    if proceeding is not None:
        member_ids = case_people.party_ids(proceeding)
        if not member_ids:
            return []
        live = live.filter(id__in=member_ids)
    names = [(p.id, p.name, p) for p in live.only("id", "name", "kind", "short_name")]
    alias_rows = PartyIdentifier.objects.filter(
        kind__in=[PartyIdentifier.Kind.NAME, PartyIdentifier.Kind.ALIAS], party__in=live
    ).select_related("party")
    names += [(a.party_id, a.value, a.party) for a in alias_rows]
    for pid, other, party in names:
        other_key = _name_key(other)
        if not other_key:
            continue
        score = 1.0 if other_key == key else SequenceMatcher(None, key, other_key).ratio()
        if score >= 0.82 and score > scored.get(pid, (0, None))[0]:
            scored[pid] = (score, party)
    ranked = sorted(scored.values(), key=lambda x: (-x[0], x[1].name))
    if kind:
        # Same kind first; a person and a company with one name are still worth showing.
        ranked.sort(key=lambda x: x[1].kind != kind)
    return [(party, score) for score, party in ranked[:limit]]


# --- references and removal ----------------------------------------------------------------

# Rows that belong to the party's place in the case rather than referring to it.
# The lead party is also a ClaimParty row; an application's respondent picks also fill its respondents list.
_NOT_REFERENCES = {"group_memberships", "claims_advanced", "application_links"}
_REFERENCE_LABELS = {
    "cases.ClaimParty": ("claim", "claims"),
    "cases.Position": ("position", "positions"),
    "cases.PleadingVersion": ("pleading", "pleadings"),
}


def party_references(pp: ProceedingParty) -> list[dict]:
    """What refers to this party in the case, by kind: claims, positions, documents, events…

    Found from the model relations, so product modules' records are counted without core
    knowing about them.
    """
    out = []
    for rel in pp._meta.related_objects:
        if rel.get_accessor_name() in _NOT_REFERENCES:
            continue
        if rel.many_to_many:
            count = rel.related_model.objects.filter(**{rel.field.name: pp}).count()
        elif rel.one_to_many or rel.one_to_one:
            count = rel.related_model.objects.filter(**{rel.field.name: pp}).count()
        else:
            continue
        if count:
            meta = rel.related_model._meta
            one, many = _REFERENCE_LABELS.get(meta.label, (str(meta.verbose_name), str(meta.verbose_name_plural)))
            out.append({"model": meta.label, "label": one if count == 1 else many, "count": count})
    return sorted(out, key=lambda r: r["model"])


@transaction.atomic
def remove_party(pp: ProceedingParty, *, on=None) -> str:
    """Take a party out of the case. Referenced parties are kept and marked Removed, so earlier
    filings and claims still name them; an unreferenced row is deleted. Returns "removed" or "deleted"."""
    from django.utils import timezone

    if party_references(pp):
        pp.status = ProceedingParty.Status.REMOVED
        pp.removed_on = on or timezone.localdate()
        pp.save(update_fields=["status", "removed_on"])
        result = "removed"
    else:
        pp.group_memberships.all().delete()
        pp.delete()
        result = "deleted"
    refresh_title(pp.proceeding)
    return result


@transaction.atomic
def restore_party(pp: ProceedingParty) -> None:
    pp.status = (
        ProceedingParty.Status.NAMED if pp.proceeding.court_file_number else ProceedingParty.Status.PROPOSED
    )
    pp.removed_on = None
    pp.save(update_fields=["status", "removed_on"])
    refresh_title(pp.proceeding)
