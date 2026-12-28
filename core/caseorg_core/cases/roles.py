"""One person holds a role once in a case, also after two records of them were merged.

A merge moves a role to the kept record. When the kept record has that role itself, the merged record's stays as it was,
because filed documents, answers and claims may name it; it is then a *double* of the kept one's. Lists of who is in a
case leave doubles out (``counted``), and where a record names a double, the kept person is shown (``standing``). No
record is changed by either.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.apps import apps
from django.db.models import Exists, OuterRef, Q, Subquery

from .merge_models import active_merges
from .merge_rows import here
from .models import ProceedingParty


def _own_role():
    """The kept record's own role beside the outer one. One it was removed from does not stand for one still in use."""
    kept = active_merges().filter(merged_id=OuterRef(OuterRef("party_id"))).order_by("id").values("kept_id")[:1]
    return ProceedingParty.objects.filter(
        Q(status=OuterRef("status")) | ~Q(status=ProceedingParty.Status.REMOVED),
        proceeding_id=OuterRef("proceeding_id"), role=OuterRef("role"), party_id=Subquery(kept))


def counted(roles):
    """These roles (a queryset of ``ProceedingParty``) without the doubles."""
    return roles.filter(~Exists(_own_role()))


def kept_roles(roles: Iterable[ProceedingParty | None]) -> dict[int, ProceedingParty]:
    """{id of each double among these roles: the kept person's role}. Empty when there is none."""
    roles = [r for r in roles if r is not None]
    found = {r.pk: r for r in roles}
    instead: dict[int, int] = {}
    ask = set(found)
    while ask:  # a kept record may itself have been merged into another
        pairs = dict(ProceedingParty.objects.filter(pk__in=ask).annotate(own=Subquery(_own_role().values("pk")[:1]))
                     .filter(own__isnull=False).values_list("pk", "own"))
        instead.update(pairs)
        ask = set(pairs.values()) - instead.keys()
    if not instead:
        return {}
    more = ProceedingParty.objects.select_related("party", "proceeding").in_bulk(set(instead.values()) - found.keys())
    out: dict[int, ProceedingParty] = {}
    for double in instead.keys() & found.keys():
        pk = double
        while pk in instead:
            pk = instead[pk]
        out[double] = found.get(pk) or more[pk]
    return out


def standing(roles: Iterable[ProceedingParty], kept: dict | None = None) -> list[ProceedingParty]:
    """These roles in their order, with the kept person's role in place of a double, and each one once. For many lists,
    pass ``kept_roles`` of all of them."""
    roles = list(roles)
    kept = kept_roles(roles) if kept is None else kept
    return list({r.pk: r for r in (kept.get(r.pk, r) for r in roles)}.values())


def shown(role: ProceedingParty | None) -> ProceedingParty | None:
    """The kept person's role when this one is a double, else itself. For one role; a list uses the functions around it."""
    return role and kept_roles([role]).get(role.pk, role)


def show_kept(*rows_and_field) -> None:
    """For a list about to be shown: ``show_kept((positions, "party"), (claims, "advanced_by"))`` puts the kept person's
    role in place of a double on these loaded rows. Nothing is saved, and none of these rows may be saved afterwards."""
    pairs = [(row, field) for rows, field in rows_and_field for row in rows]
    kept = kept_roles(getattr(row, field) for row, field in pairs)
    for row, field in pairs:
        if instead := kept.get(getattr(row, f"{field}_id")):
            setattr(row, field, instead)


def with_doubles(role: ProceedingParty) -> set[int]:
    """The ids that stand for this role: its own and its doubles', for finding what was recorded for either."""
    others = ProceedingParty.objects.filter(proceeding_id=role.proceeding_id, role=role.role)
    return {role.pk} | {pk for pk, kept in kept_roles(others).items() if kept.pk == role.pk}


def own_first(role: ProceedingParty) -> list[int]:
    """``with_doubles`` in the order their records count: this role's own, then the kept role's, then the others'. The
    first that has a record is the one to change, so that no second one is added for the same person."""
    kept = shown(role)
    return list(dict.fromkeys([role.pk, kept.pk, *sorted(with_doubles(kept))]))


def moved_from(role_id) -> int | None:
    """The merged record a merge took this role from, while that merge stands (for ``sync.give_way``)."""
    kept_id = ProceedingParty.objects.filter(pk=role_id).values_list("party_id", flat=True).first()
    label = ProceedingParty._meta.label
    for record in active_merges().filter(kept_id=kept_id).order_by("-id"):
        for name, pk, _field, *shared in record.moved:
            if name == label and here(apps.get_model(name), pk, *shared) == role_id:
                return record.merged_id
    return None
