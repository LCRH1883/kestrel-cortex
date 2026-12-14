"""Sender names: your overlay on the names an export uses (ParticipantMapping).

The raw sender stays in every message as the export wrote it. A mapping gives it the name to show, or
links it to a party of the case; several raw names given the same name (or party) read as one person.
Mappings belong to the chat, not to a parse, so they survive re-reading and need no re-parse.

Where the export gives an account identity (``ChatParticipant.handle``; Teams: email or Entra ID), a mapping is
for that account: it also names every other display name the account has, in this chat and in the other chats
the caller says may be consulted (those visible in the same proceeding). A mapping made for the exact name in
the chat itself always wins. Exports without identities (WhatsApp, SMS, KakaoTalk) match by name and number only.

Given the proceeding, a sender with no name of yours is shown as the person of the case whose verified number or
account it has (identities.link); weaker matches are only listed as suggestions.
"""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, Proceeding

from ..models import ChatParticipant, ChatSource, ParticipantMapping
from . import identities

Names = dict[tuple[str, str], str]


def sender_rows(rows):
    # Older private imports lack account metadata. Never combine two known accounts by display name.
    first = {}
    for row in rows:
        if row["sender"] and row.get("kind") != "system":
            key = (row["sender"], row.get("phone", ""), row.get("handle", ""))
            row["sender_seq"] = first.setdefault(key, row["seq"])
    return rows


def _shown(mp: ParticipantMapping) -> str:
    return mp.display_name or (mp.party.name if mp.party_id else "")


def _handles(source_ids: set[int]) -> dict[int, dict[tuple[str, str], str]]:
    """{source id: {(raw name, phone): account identity}} from each chat's current reading."""
    runs = dict(ChatSource.objects.filter(id__in=source_ids, current_run__isnull=False)
                .values_list("current_run_id", "id"))
    out: dict[int, dict[tuple[str, str], str]] = defaultdict(dict)
    for p in ChatParticipant.objects.filter(run_id__in=list(runs)).exclude(handle=""):
        out[runs[p.run_id]][(p.name, p.phone)] = p.handle
    return out


def names_for(source_ids, shared=(), proceeding: Proceeding | None = None) -> dict[int, Names]:
    """{source id: {(raw name, phone): name to show}} for mappings that rename someone.

    ``shared``: ids of chats whose mappings may name the same account here (pass only chats the reader may see).
    ``proceeding``: also show senders linked to a person of that case by a verified number or account.
    """
    ids = set(source_ids)
    out = _mapped(ids, shared)
    if proceeding is not None:
        _linked(out, ids, proceeding)
    return out


def _senders(ids: set[int]) -> dict[int, list[identities.Sender]]:
    runs = dict(ChatSource.objects.filter(id__in=ids, current_run__isnull=False).values_list("current_run_id", "id"))
    out: dict[int, list[identities.Sender]] = defaultdict(list)
    for p in ChatParticipant.objects.filter(run_id__in=list(runs)):
        out[runs[p.run_id]].append(identities.Sender(p.name, p.phone, p.handle, p.is_self))
    return out


def _linked(out: dict[int, Names], ids: set[int], proceeding: Proceeding) -> None:
    by_source = _senders(ids)
    links = identities.link(proceeding, [s for rows in by_source.values() for s in rows])
    for sid, rows in by_source.items():
        for s in rows:
            hit = links.get(s.key, {}).get("linked")
            if hit and s.key not in out[sid]:
                out[sid][s.key] = hit["party"]["name"]


def _mapped(ids: set[int], shared) -> dict[int, Names]:
    out: dict[int, Names] = defaultdict(dict)
    for sid, rows in _mapped_rows(ids, shared).items():
        out[sid] = {key: _shown(mp) for key, mp in rows.items()}
    return out


def _mapped_rows(ids: set[int], shared) -> dict[int, dict[tuple[str, str], ParticipantMapping]]:
    """{source id: {(raw name, phone): the mapping that names that sender}}."""
    pool = ids | set(shared)
    out: dict[int, dict[tuple[str, str], ParticipantMapping]] = defaultdict(dict)
    maps = list(ParticipantMapping.objects.filter(source_id__in=pool).select_related("party")
                .order_by("-updated_at", "-id"))
    for mp in maps:
        if _shown(mp) and mp.source_id in ids:
            out[mp.source_id][(mp.name, mp.phone)] = mp
    handles = _handles(pool)
    if not handles:
        return out
    # By account: the chat's own mapping first, else the newest one in any chat that may be consulted.
    own: dict[int, dict[str, ParticipantMapping]] = defaultdict(dict)
    anywhere: dict[str, ParticipantMapping] = {}
    for mp in maps:
        handle = mp.handle or handles.get(mp.source_id, {}).get((mp.name, mp.phone), "")
        if _shown(mp) and handle:
            own[mp.source_id].setdefault(handle, mp)
            anywhere.setdefault(handle, mp)
    for sid in ids:
        for key, handle in handles.get(sid, {}).items():
            mp = own[sid].get(handle) or anywhere.get(handle)
            if mp and key not in out[sid]:
                out[sid][key] = mp
    return out


def parties_for(source_ids, shared=(), proceeding: Proceeding | None = None) -> dict[int, dict[tuple[str, str], dict]]:
    """{source id: {(raw name, phone): {"party": id or None, "by": "mapping" | "phone" | "account"}}}: who each
    sender is, decided exactly as ``names_for`` decides the name to show. A sender you gave a name of your own
    without choosing a person is there with no party, so a weaker link never claims it."""
    ids = set(source_ids)
    out: dict[int, dict[tuple[str, str], dict]] = defaultdict(dict)
    for sid, rows in _mapped_rows(ids, shared).items():
        for key, mp in rows.items():
            out[sid][key] = {"party": mp.party_id, "by": "mapping"}
    if proceeding is not None:
        by_source = _senders(ids)
        links = identities.link(proceeding, [s for rows in by_source.values() for s in rows])
        for sid, rows in by_source.items():
            for s in rows:
                hit = links.get(s.key, {}).get("linked")
                if hit and s.key not in out[sid]:
                    out[sid][s.key] = {"party": hit["party"]["id"], "by": hit["by"]}
    return out


def shown(names: Names, sender: str, phone: str = "") -> str:
    """The name to show for a sender: a mapping for that name and number, else for the name alone."""
    if not sender:
        return ""
    return names.get((sender, phone)) or names.get((sender, "")) or sender


def party_choices(proceeding: Proceeding) -> list[dict]:
    roles = case_people.members(proceeding)
    parties = Party.objects.filter(id__in=roles).order_by("name", "id")
    return [{"id": p.id, "name": p.name, "role": roles[p.id]} for p in parties]


def people(proceeding: Proceeding, source: ChatSource, shared=()) -> dict:
    """Senders of the current reading with their mapping, plus mappings for names it no longer has.

    ``inherited`` marks a sender shown under a name given to the same account under another name or in another
    chat (``shared``, as for ``names_for``)."""
    resolved = _mapped_rows({source.id}, shared)[source.id]
    names = {key: _shown(mp) for key, mp in resolved.items()}
    found = {(p.name, p.phone): p for p in ChatParticipant.objects.filter(run_id=source.current_run_id)}
    links = identities.link(proceeding, [identities.Sender(p.name, p.phone, p.handle, p.is_self)
                                         for p in found.values()])
    maps = {(m.name, m.phone): m for m in ParticipantMapping.objects.filter(source=source).select_related("party")}
    rows = []
    for key in sorted(found.keys() | maps.keys(), key=lambda k: (-(found[k].message_count if k in found else 0), k)):
        p, m = found.get(key), maps.get(key)
        verified = links.get(key, {}).get("linked")
        party_id = resolved[key].party_id if key in resolved else verified["party"]["id"] if verified else None
        rows.append({
            "name": key[0], "phone": key[1], "message_count": p.message_count if p else 0,
            "is_self": bool(p and p.is_self), "in_reading": p is not None,
            "display_name": m.display_name if m else "", "note": m.note if m else "",
            "party": {"id": m.party_id, "name": m.party.name} if m and m.party_id else None,
            "resolved_party": party_id,
            "shown": (_shown(m) if m else "") or names.get(key) or key[0],
            "handle": (p.handle if p else "") or (m.handle if m else ""),
            "inherited": not (m and _shown(m)) and key in names,
            "link": links.get(key, {}).get("linked"),
            "suggested": [h for h in links.get(key, {}).get("suggested", [])
                          if not (m and m.party_id == h["party"]["id"])],
        })
        if not (m and _shown(m)) and not rows[-1]["inherited"] and rows[-1]["link"]:
            rows[-1]["shown"] = rows[-1]["link"]["party"]["name"]
    return {"people": rows, "parties": party_choices(proceeding)}


class PeopleError(ValueError):
    pass


@transaction.atomic
def set_mapping(*, proceeding: Proceeding, source: ChatSource, name: str, phone: str, display_name: str,
                party_id: int | None, note: str, user) -> None:
    """Save (or, when nothing is left, remove) the mapping for one raw name and number."""
    if party_id is not None and not case_people.is_member(proceeding, party_id):
        raise PeopleError("Choose a person of this case.")
    known = ChatParticipant.objects.filter(run_id=source.current_run_id, name=name, phone=phone).first()
    current = ParticipantMapping.objects.filter(source=source, name=name, phone=phone).first()
    if known is None and current is None:
        raise PeopleError("No sender with that name in this chat.")
    display_name, note = display_name.strip(), note.strip()
    if not display_name and party_id is None and not note:
        if current is not None:
            current.delete()
        return
    ParticipantMapping.objects.update_or_create(
        source=source, name=name, phone=phone,
        defaults={"display_name": display_name, "party_id": party_id, "note": note, "updated_by": user,
                  "handle": (known.handle if known else "") or (current.handle if current else "")},
    )


def create_person(proceeding, name, user):
    """Called inside the sender link transaction. Never copy message text into the case."""
    try:
        person, _ = case_people.create_mentioned_person(proceeding=proceeding, name=name, user=user)
    except case_people.CannotAdd as exc:
        raise PeopleError(str(exc)) from exc
    return person.pk
