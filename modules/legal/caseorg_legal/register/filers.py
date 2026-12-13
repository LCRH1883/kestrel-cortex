"""Case-scoped party and group selections for filing authors and register filters."""

from django.db.models import Prefetch, Q
from django.utils.text import Truncator

from caseorg_core.cases.models import PartyGroup, ProceedingParty
from caseorg_core.cases.parties import group_members, replace_selection

from .models import DocumentFiler


def _case_choices(proceeding, model, raw):
    if not isinstance(raw, list) or any(type(pk) is not int or pk < 1 for pk in raw):
        raise ValueError("Choose parties and groups using their case IDs.")
    if not raw:
        return []
    choices = model.objects.filter(proceeding=proceeding, pk__in=raw)
    if model is ProceedingParty:
        choices = choices.select_related("party")
    choices = list(choices.order_by("id"))
    if len(choices) != len(set(raw)):
        raise ValueError("Every party and group must belong to this case.")
    return choices


def resolve(proceeding, payload):
    """Accept the new arrays or the legacy optional party and party group."""
    if "party_ids" in payload or "group_ids" in payload:
        return (
            _case_choices(proceeding, ProceedingParty, payload.get("party_ids", [])),
            _case_choices(proceeding, PartyGroup, payload.get("group_ids", [])),
        )
    return (
        _case_choices(proceeding, ProceedingParty, [payload["party_id"]] if payload.get("party_id") else []),
        _case_choices(proceeding, PartyGroup, [payload["party_group_id"]] if payload.get("party_group_id") else []),
    )


def write(family, parties, groups):
    """Keep singleton selections compatible with older callers and stored records."""
    multiple = len(parties) + len(groups) > 1
    family.party = parties[0] if parties and not multiple else None
    family.party_group = groups[0] if groups and not multiple else None
    family.save(update_fields=["party", "party_group", "updated_at"])
    current = family.filer_links.all()
    if multiple:
        replace_selection(
            current,
            lambda **target: DocumentFiler(family=family, **target),
            proceeding_id=family.proceeding_id,
            party_ids=[party.id for party in parties],
            group_ids=[group.id for group in groups],
        )
    else:
        current.delete()


def selection(family):
    parties = [family.party] if family.party_id else []
    groups = [family.party_group] if family.party_group_id else []
    for link in family.filer_links.all():
        if link.party_id:
            parties.append(link.party)
        else:
            groups.append(link.group)
    return parties, groups


def labels(parties, groups):
    return [group.name for group in groups] + [party.party.display_name for party in parties]


def actor_label(parties, groups):
    return Truncator(", ".join(labels(parties, groups))).chars(160)


def serialize(parties, groups):
    return {
        "parties": [
            {"id": party.id, "name": party.party.display_name, "role": party.role, "role_label": party.get_role_display()}
            for party in parties
        ],
        "groups": [{"id": group.id, "name": group.name, "kind": group.kind, "role": group.role} for group in groups],
    }


def prefetch():
    return Prefetch("filer_links", queryset=DocumentFiler.objects.select_related("party__party", "group"))


def filter_ids(proceeding, party_ids, group_ids):
    """A collective filter covers current group members and any filer groups containing them."""
    parties = {pk for pk in party_ids if pk is not None}
    groups = {pk for pk in group_ids if pk is not None}
    memberships = {
        group.id: {party.id for party in group_members(group)}
        for group in PartyGroup.objects.filter(proceeding=proceeding)
    }
    for group_id in groups:
        parties.update(memberships.get(group_id, ()))
    groups.update(group_id for group_id, members in memberships.items() if parties.intersection(members))
    return parties, groups


def filter_query(parties, groups, prefix=""):
    return Q(**{f"{prefix}party_id__in": parties}) | Q(**{f"{prefix}party_group_id__in": groups}) | Q(
        **{f"{prefix}filer_links__party_id__in": parties}
    ) | Q(**{f"{prefix}filer_links__group_id__in": groups})
