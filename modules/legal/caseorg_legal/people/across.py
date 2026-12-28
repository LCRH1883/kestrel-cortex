"""Everyone who is a person of any case, with what they are in each case (plan §10.4).

A person of a case is a party to the claim (``cases.ProceedingParty``) or has a case role (``CaseRole``). A record
merged into another one is left out: its roles moved to the record that was kept. Filters by case, role and side
apply to one role together, so "lawyer" and "opposing" finds opposing lawyers, not a lawyer who is also an opposing
party somewhere else. Search looks in names, short names and every identifier (numbers, emails, aliases, chat
names); a number is also found by its digits alone, however it was written.
"""

from __future__ import annotations

import re
from collections import defaultdict

from caseorg_core.cases.merge_models import merges, resolve
from caseorg_core.cases.models import Party, PartyIdentifier, ProceedingParty
from caseorg_core.cases.roles import kept_roles, standing

from .models import CaseRole

SIDE_LABELS = dict(CaseRole.Side.choices)
MIN_DIGITS = 4


def _case(proceeding) -> dict:
    return {"code": proceeding.code, "label": proceeding.label or proceeding.title or proceeding.code}


def _party_row(pp: ProceedingParty) -> dict:
    return {
        "source": "party", "id": pp.id, "case": _case(pp.proceeding),
        "role": pp.role, "role_label": pp.get_role_display(), "title": "",
        "side": pp.side, "side_label": pp.get_side_display(),
        "status": pp.status, "status_label": pp.get_status_display(),
        "connection": "", "connection_label": "", "acts_for": [], "firm": "", "is_current": pp.status != "removed",
    }


def _role_row(r: CaseRole, kept: dict) -> dict:
    return {
        "source": "case_role", "id": r.id, "case": _case(r.proceeding),
        "role": r.role, "role_label": r.get_role_display(), "title": r.title,
        "side": r.side, "side_label": r.get_side_display(),
        "status": r.status, "status_label": r.get_status_display(),
        "connection": r.connection, "connection_label": r.get_connection_display(),
        "acts_for": [pp.party.name for pp in standing(r.acts_for.all(), kept)], "firm": r.firm.name if r.firm_id else "",
        "is_current": r.is_current,
    }


def _roles() -> dict[int, list[dict]]:
    """{party id: their roles in every case}, parties to the claim first, then by case."""
    out: dict[int, list[dict]] = defaultdict(list)
    roles = (CaseRole.objects.select_related("proceeding", "firm").prefetch_related("acts_for__party")
             .order_by("proceeding__code", "id"))
    # A witness recorded as a party before witnesses became case roles shows once, as the case role.
    copied = set(roles.filter(role=CaseRole.Role.WITNESS).values_list("proceeding_id", "party_id"))
    for pp in ProceedingParty.objects.select_related("proceeding").order_by("proceeding__code", "order", "id"):
        if pp.role == ProceedingParty.Role.WITNESS and (pp.proceeding_id, pp.party_id) in copied:
            continue
        out[pp.party_id].append(_party_row(pp))
    kept = kept_roles(pp for r in roles for pp in r.acts_for.all())
    for r in roles:
        out[r.party_id].append(_role_row(r, kept))
    return out


def _matches(q: str, party: Party, identifiers: list[str]) -> bool:
    texts = [party.name, party.short_name, *identifiers]
    if any(q in t.casefold() for t in texts):
        return True
    digits = re.sub(r"\D", "", q)
    typed_a_number = len(digits) >= MIN_DIGITS and not re.search(r"[^\d\s()+.\-]", q)
    return typed_a_number and any(digits in re.sub(r"\D", "", t) for t in identifiers)


def _options(roles: dict[int, list[dict]]) -> dict:
    cases, role_labels = {}, {}
    for rows in roles.values():
        for r in rows:
            cases[r["case"]["code"]] = r["case"]
            role_labels.setdefault(r["role"], r["role_label"])
    # "Witness" is both a non-party on the claim and a case role: one choice, in the shorter words.
    role_labels.update({k: v for k, v in CaseRole.Role.choices if k in role_labels})
    return {
        "cases": [cases[c] for c in sorted(cases)],
        "roles": [{"value": k, "label": v} for k, v in sorted(role_labels.items(), key=lambda kv: kv[1])],
        "sides": [{"value": k, "label": v} for k, v in CaseRole.Side.choices],
    }


def listing(*, q: str = "", case: str = "", role: str = "", side: str = "", kind: str = "") -> dict:
    roles = _roles()
    into = merges()
    merged = set(into)
    parties = Party.objects.filter(id__in=[i for i in roles if i not in merged]).order_by("name", "id")
    if kind:
        parties = parties.filter(kind=kind)
    identifiers: dict[int, list[str]] = defaultdict(list)
    q = " ".join(q.casefold().split())
    if q:
        for party_id, value in PartyIdentifier.objects.filter(party__in=parties).values_list("party_id", "value"):
            identifiers[party_id].append(value)
    people = []
    for p in parties:
        if q and not _matches(q, p, identifiers[p.id]):
            continue
        rows = roles[p.id]
        if case:
            rows = [r for r in rows if r["case"]["code"] == case]
            if not rows:
                continue
        if (role or side) and not any(
                (not role or r["role"] == role) and (not side or r["side"] == side) for r in rows):
            continue
        people.append({"party_id": p.id, "name": p.name, "short_name": p.short_name, "kind": p.kind, "roles": rows})
    live = {
        i: ([r for r in rows if r["case"]["code"] == case] if case else rows)
        for i, rows in roles.items()
        if i not in merged
    }
    listed = {p["party_id"] for p in people}
    return {"people": people, **_options(live),
            "merged": {pk: kept for pk in into if (kept := resolve(pk, into)) in listed}}
