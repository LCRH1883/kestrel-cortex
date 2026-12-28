"""People on a letter: how they are stored, shown and offered as recipients."""

from __future__ import annotations

from functools import cache
from itertools import islice

from caseorg_core.cases.models import Party, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.groups import ensure_role_groups, list_groups
from caseorg_core.cases.parties import group_members
from caseorg_core.cases.roles import counted, kept_roles, standing
from caseorg_legal.people.models import CaseRole

from .correspondence_models import CorrespondenceEntry
from .letter_templates import party_entry, person_entry, party_contact_info


def _normalize_participants(raw) -> list[dict]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Participants must be a list.")
    cleaned: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "custom").strip()
        if kind not in ("group", "party", "person", "custom"):
            kind = "custom"
        raw_id = item.get("id")
        parsed_id = int(raw_id) if isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit()) else None
        name = str(item.get("name") or "").strip()[:240]
        if not name and parsed_id is None:
            continue
        cleaned.append({
            "kind": kind,
            "id": parsed_id,
            "name": name,
            "role_label": str(item.get("role_label") or "").strip()[:120],
            "email": str(item.get("email") or "").strip()[:320],
            "address": str(item.get("address") or "").strip()[:500],
        })
    return cleaned


def _is_recorded(entry: CorrespondenceEntry) -> bool:
    """Signed, sent or received: what it says stays as it was."""
    return entry.status not in (CorrespondenceEntry.Status.DRAFT, CorrespondenceEntry.Status.READY_FOR_SIGNATURE)


def _enrich_participants(proceeding: Proceeding, items: list[dict], *, recorded: bool = False) -> list[dict]:
    """Ensure participant entries carry resolved names, roles, emails, and group member counts. ``recorded``: signed, sent
    or received, so the names written in it stay."""
    if not items:
        return []
    from caseorg_core.cases import case_people

    # One call covers all draft or all recorded letters in this request.
    # Nothing is cached between proceedings, edits or changes of access.
    contacts, members_for, resolve = cache(party_contact_info), cache(group_members), cache(person_entry)
    group_ids = {i["id"] for i in items if i.get("kind") == "group" and i.get("id")}
    role_ids = {i["id"] for i in items if i.get("kind") == "party" and i.get("id")}
    groups_by_id = {g.id: g for g in PartyGroup.objects.filter(proceeding=proceeding, pk__in=group_ids)}
    parties_by_id = {
        pp.id: pp for pp in ProceedingParty.objects.filter(proceeding=proceeding, pk__in=role_ids).select_related("party")
    }
    kept = kept_roles(parties_by_id.values())
    if not recorded:
        items = [{**i, **dict(zip(("id", "name"), resolve(int(i["id"]), i.get("name") or "")))}
                 if i.get("kind") == "person" and i.get("id") else i for i in items]
    person_ids = {int(i["id"]) for i in items if i.get("kind") == "person" and i.get("id")}
    if person_ids:
        person_ids.intersection_update(case_people.party_ids(proceeding))
    people_by_id = {p.id: p for p in Party.objects.filter(id__in=person_ids)}

    out = []
    for item in items:
        kind = item.get("kind") or "custom"
        pid = item.get("id")
        rec = dict(item)
        if kind == "group" and pid in groups_by_id:
            g = groups_by_id[pid]
            members = members_for(g)
            rec["name"] = rec.get("name") or g.name
            rec["role_label"] = "Group"
            rec["member_names"] = [m.party.display_name for m in members]
        elif kind == "party" and pid in parties_by_id:
            pp = parties_by_id[pid]
            own = kept.get(pid, pp)
            if recorded:
                pp, rec["name"] = own, rec.get("name") or own.party.display_name
            else:
                pp, rec["name"] = party_entry(pp, own, rec.get("name") or "")
                rec["id"] = pp.id
            rec["role_label"] = rec.get("role_label") or pp.get_role_display()
            if not rec.get("email") or not rec.get("address"):
                em, ad = contacts(pp.party)
                rec["email"] = rec.get("email") or em
                rec["address"] = rec.get("address") or ad
        elif kind == "person" and pid in people_by_id:
            p = people_by_id[pid]
            rec["name"] = rec.get("name") or p.display_name
            if not rec.get("email") or not rec.get("address"):
                em, ad = contacts(p)
                rec["email"] = rec.get("email") or em
                rec["address"] = rec.get("address") or ad
        out.append(rec)
    return out


def participant_lists(proceeding: Proceeding, entries: list[CorrespondenceEntry]) -> dict[int, dict]:
    """Resolve people together, then restore each letter's fields and their original order."""
    out = {e.pk: {} for e in entries}
    for recorded in (False, True):
        parts = [(e.pk, name, getattr(e, name) or []) for e in entries if _is_recorded(e) == recorded
                 for name in ("from_entries", "to_entries", "cc_entries")]
        flat = [item for _, _, items in parts for item in items]
        people = iter(_enrich_participants(proceeding, flat, recorded=recorded))
        for pk, name, items in parts:
            out[pk][name] = list(islice(people, len(items)))
    return out


# ------------------------------------------------------------------ recipient directory


def list_recipient_options(proceeding: Proceeding) -> dict:
    """Return all selectable senders/recipients: party groups, parties, and case people (lawyers, witnesses, etc.)."""
    ensure_role_groups(proceeding)
    groups = list_groups(proceeding)

    parties_rows = []
    for pp in (
        counted(ProceedingParty.objects.filter(proceeding=proceeding))
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
        .order_by("role", "order", "id")
    ):
        em, ad = party_contact_info(pp.party)
        parties_rows.append({
            "id": pp.id,
            "party_id": pp.party_id,
            "name": pp.party.display_name,
            "role": pp.role,
            "role_label": pp.get_role_display(),
            "side": pp.side,
            "email": em,
            "address": ad,
        })

    people_rows = []
    seen_person_ids: set[int] = set()
    case_roles = list(
        CaseRole.objects.filter(proceeding=proceeding)
        .select_related("party", "firm")
        .prefetch_related("acts_for__party")
        .order_by("role", "id")
    )
    kept = kept_roles(a for cr in case_roles for a in cr.acts_for.all())
    for cr in case_roles:
        em, ad = party_contact_info(cr.party)
        acts_for_names = [a.party.display_name for a in standing(cr.acts_for.all(), kept)]
        seen_person_ids.add(cr.party_id)
        people_rows.append({
            "id": cr.party_id,
            "case_role_id": cr.id,
            "name": cr.party.display_name,
            "role": cr.role,
            "role_label": cr.title or cr.get_role_display(),
            "side": cr.side,
            "firm_name": cr.firm.display_name if cr.firm_id else "",
            "acts_for": acts_for_names,
            "email": em,
            "address": ad,
        })

    return {
        "groups": groups,
        "parties": parties_rows,
        "people": people_rows,
    }
