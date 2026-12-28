"""Party groups in a proceeding, and what one side of a claim selects.

Role groups (everyone in a role) are stored the first time a case lists its groups, so claims and
relief can point at them; their members follow the parties' roles. Custom groups list their
members and may sit inside a role group or another custom group.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import ProtectedError

from .models import ClaimIssue, ClaimParty, Joinder, PartyGroup, PartyGroupMember, Proceeding, ProceedingParty
from .roles import standing
from .parties import covered_by_links, group_members, membership_changed, role_group, set_claim_selection

# Roles that make a group. Witnesses are not parties to the claim.
GROUP_ROLES = [r for r in ProceedingParty.Role.values if r != ProceedingParty.Role.WITNESS]


class GroupError(ValueError):
    """A group change that the rules refuse; the message is shown to the user."""


def ensure_role_groups(proceeding: Proceeding) -> None:
    """Store a role group for every role that has a party in this case."""
    roles = set(
        ProceedingParty.objects.filter(proceeding=proceeding, role__in=GROUP_ROLES)
        .exclude(status=ProceedingParty.Status.REMOVED)
        .values_list("role", flat=True)
    )
    for role in roles:
        role_group(proceeding, role)


def group_payload(group: PartyGroup, members: list[ProceedingParty] | None = None) -> dict:
    members = group_members(group) if members is None else members
    return {
        "id": group.id,
        "kind": group.kind,
        "role": group.role,
        "name": group.name,
        "defined_term": group.defined_term,
        "parent_id": group.parent_id,
        "order": group.order,
        "notes": group.notes,
        "member_ids": [m.id for m in members],
        "used_by": _use_count(group),
    }


def _use_count(group: PartyGroup) -> int:
    """How many selections (claims, relief, applications…) point at the group (any app's protected links)."""
    total = 0
    for rel in group._meta.related_objects:
        if rel.one_to_many and rel.field.name == "group" and rel.related_model is not PartyGroupMember:
            total += rel.related_model._default_manager.filter(group=group).count()
    return total


def list_groups(proceeding: Proceeding) -> list[dict]:
    """Role groups in role order, then custom groups in their order."""
    ensure_role_groups(proceeding)
    groups = list(PartyGroup.objects.filter(proceeding=proceeding))
    rank = {r: i for i, r in enumerate(GROUP_ROLES)}
    groups.sort(key=lambda g: (g.kind != PartyGroup.Kind.ROLE, rank.get(g.role, 99), g.order, g.id))
    return [group_payload(g) for g in groups]


def _check_parent(group: PartyGroup | None, parent: PartyGroup | None, proceeding: Proceeding) -> None:
    if parent is None:
        return
    if parent.proceeding_id != proceeding.id:
        raise GroupError("The parent group is not in this case.")
    node: PartyGroup | None = parent
    while node is not None:
        if group is not None and node.id == group.id:
            raise GroupError("A group can't sit inside itself or one of its own subgroups.")
        node = node.parent


def _members(proceeding: Proceeding, ids: list[int]) -> list[ProceedingParty]:
    found = list(ProceedingParty.objects.filter(proceeding=proceeding, id__in=ids))
    if len(found) != len(set(ids)):
        raise GroupError("Every member must be a party in this case.")
    return found


@transaction.atomic
def create_group(
    proceeding: Proceeding,
    *,
    name: str,
    defined_term: str = "",
    parent: PartyGroup | None = None,
    notes: str = "",
    member_ids: list[int] = (),
) -> PartyGroup:
    _check_parent(None, parent, proceeding)
    order = PartyGroup.objects.filter(proceeding=proceeding, kind=PartyGroup.Kind.CUSTOM).count() + 1
    group = PartyGroup.objects.create(
        proceeding=proceeding,
        kind=PartyGroup.Kind.CUSTOM,
        name=name,
        defined_term=defined_term,
        parent=parent,
        notes=notes,
        order=order,
    )
    for pp in _members(proceeding, list(member_ids)):
        PartyGroupMember.objects.create(group=group, party=pp)
    return group


@transaction.atomic
def update_group(group: PartyGroup, changes: dict) -> PartyGroup:
    """Apply name, defined_term, notes, parent and member_ids. Role groups take only the first three."""
    is_role = group.kind == PartyGroup.Kind.ROLE
    if is_role and ({"parent", "member_ids"} & changes.keys()):
        raise GroupError("Members of a role group follow the parties' roles, and it can't sit inside another group.")
    for field in ("name", "defined_term", "notes"):
        if field in changes:
            setattr(group, field, changes[field])
    if "parent" in changes:
        _check_parent(group, changes["parent"], group.proceeding)
        group.parent = changes["parent"]
    group.save()
    if "member_ids" in changes:
        wanted = {pp.id for pp in _members(group.proceeding, changes["member_ids"])}
        removed, _ = PartyGroupMember.objects.filter(group=group).exclude(party_id__in=wanted).delete()
        have = set(PartyGroupMember.objects.filter(group=group).values_list("party_id", flat=True))
        additions = [PartyGroupMember(group=group, party_id=pid) for pid in wanted - have]
        PartyGroupMember.objects.bulk_create(additions)
        if removed or additions:
            membership_changed.send(sender=PartyGroupMember, group_id=group.pk)
    return group


def delete_group(group: PartyGroup) -> None:
    if group.kind == PartyGroup.Kind.ROLE:
        raise GroupError("A role group can't be deleted; it lists everyone in that role.")
    try:
        group.delete()
    except ProtectedError:
        raise GroupError(
            "Claims, relief or applications are made by or against this group. Choose other parties there first."
        ) from None


# --- one side of a claim -------------------------------------------------------------------

JOINDER_FIELD = {ClaimParty.Relation.ADVANCED_BY: "advanced_joinder", ClaimParty.Relation.AGAINST: "against_joinder"}


def side_payload(links_qs, joinder: str) -> dict:
    """One side of a selection (claim, relief…): what is chosen, and every party it covers."""
    links = list(links_qs)
    return {
        "party_ids": [pp.id for pp in standing(l.party for l in links if l.party_id)],
        "group_ids": [l.group_id for l in links if l.group_id],
        "joinder": joinder,
        "covered": [
            {
                "id": c.party.id,
                "name": c.party.party.name,
                "short_name": c.party.party.short_name,
                "role": c.party.role,
                "role_label": c.party.get_role_display(),
                "via_group": {"id": c.via_group.id, "name": c.via_group.name} if c.via_group else None,
                "added_after_selection": c.added_after_selection,
            }
            for c in covered_by_links(links_qs)
        ],
    }


def claim_side(claim: ClaimIssue, relation: str) -> dict:
    """What one side of a claim selects, and every party that covers, with groups expanded."""
    return side_payload(claim.party_links.filter(relation=relation), getattr(claim, JOINDER_FIELD[relation]))


def claim_sides(claim: ClaimIssue) -> dict:
    return {rel: claim_side(claim, rel) for rel in ClaimParty.Relation.values}


def side_text(side: dict) -> str:
    """"the Defendants, Beta Corp.": chosen groups by name, then parties chosen on their own."""
    groups: dict[int, str] = {}
    own: list[str] = []
    for c in side["covered"]:
        if c["via_group"]:
            groups[c["via_group"]["id"]] = c["via_group"]["name"]
        else:
            own.append(c["short_name"] or c["name"])
    return ", ".join([*groups.values(), *own])


def claim_side_texts(claim: ClaimIssue) -> dict:
    """Who brings a claim and who it is against, as text, with how the parties against are joined."""
    sides = claim_sides(claim)
    joinder = sides[ClaimParty.Relation.AGAINST]["joinder"]
    return {
        "brought_by": side_text(sides[ClaimParty.Relation.ADVANCED_BY]),
        "against": side_text(sides[ClaimParty.Relation.AGAINST]),
        "against_joinder": "" if joinder in ("", "not_stated") else Joinder(joinder).label,
    }


@transaction.atomic
def set_claim_side(claim: ClaimIssue, relation: str, *, party_ids: list[int], group_ids: list[int], joinder: str | None) -> None:
    if relation not in ClaimParty.Relation.values:
        raise GroupError("Unknown side.")
    if joinder is not None and joinder not in Joinder.values:
        raise GroupError("Unknown joinder.")
    try:
        set_claim_selection(claim, relation, party_ids=party_ids, group_ids=group_ids)
    except ValueError as exc:
        raise GroupError(str(exc)) from None
    if joinder is not None:
        ClaimIssue.objects.filter(pk=claim.pk).update(**{JOINDER_FIELD[relation]: joinder})
        setattr(claim, JOINDER_FIELD[relation], joinder)
