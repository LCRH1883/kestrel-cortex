"""``person:`` in search: what a person or organisation of this case took part in.

A name matches the people of this case only (cases.case_people), by name, short name or a recorded alias; an alias an AI
suggested and nobody checked does not count. The whole name is tried first, then names containing every word typed.
Someone recorded only in another case gets the same answer as a name nobody has.

Selected: the person, events they took part in or gave a shown account of, messages they sent or received, chats they
wrote in, allegations by or against them, and the product's records about them (``record_filters``).
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Q

from caseorg_core.cases import case_people
from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import Party, PartyIdentifier
from caseorg_core.cases.name_forms import compared

from . import record_filters
from .record_filters import Picked, item_passages

UNCONFIRMED = "Sender or recipient matched to this person by name or address, not confirmed"


def matching(proceeding, value: str) -> dict[int, str]:
    """{party id: name} of the people ``value`` names in this case."""
    wanted = compared(value)
    if not wanted:
        return {}
    terms = [(pk, compared(term)) for pk, term in case_people.approved_name_terms(proceeding)]
    found = {pk for pk, term in terms if term == wanted}
    if not found:
        words = wanted.split()
        found = {pk for pk, term in terms if all(any(t.startswith(w) for t in term.split()) for w in words)}
    return dict(Party.objects.filter(id__in=found).order_by("name", "id").values_list("id", "name"))


def pick(v, value: str) -> Picked | None:
    from caseorg_core.cases.models import ClaimIssue, PartyGroup
    from caseorg_core.cases.parties import group_members
    from caseorg_core.chronology.models import EventAccount, EventRole
    from caseorg_core.chronology.services import View

    names = matching(v.p, value)
    if not names:
        return None
    keys = {f"person:{pk}" for pk in names}
    ids = with_merged(names)
    notes: dict[str, str] = {}

    events = set(EventRole.objects.filter(party_id__in=ids, event__links__proceeding=v.p).values_list("event_id", flat=True))
    view = View(v.p)
    accounts = EventAccount.objects.filter(party_id__in=ids, event__links__proceeding=v.p).select_related(
        "anchor__version", "evidence_use__anchor__version")
    events |= {a.event_id for a in accounts if view.account_visible(a)}
    keys |= {f"event:{pk}" for pk in events if pk in v.events}

    # The IDs already include merged records. Only group membership needs
    # expanding, once per group even if many claims name the same side.
    groups = PartyGroup.objects.filter(proceeding=v.p, claim_links__claim__proceeding=v.p).distinct()
    covered = [g.pk for g in groups if any(r.party_id in ids for r in group_members(g, as_recorded=True))]
    claims = ClaimIssue.objects.filter(proceeding=v.p).filter(
        Q(advanced_by__party_id__in=ids) | Q(party_links__party__party_id__in=ids) | Q(party_links__group_id__in=covered)
    )
    keys.update(f"claim:{pk}" for pk in claims.values_list("pk", flat=True))

    items, passages = _messages(v, ids, keys, notes)
    keys |= {f"item:{i}" for i in items if i in v.sc.items}
    product = record_filters.source().operator_keys(v, "person", ids)
    if product is not None:
        keys |= product.keys
    notice = ""
    if len(names) > 1:
        shown = list(names.values())
        more = f" and {len(shown) - 5} more" if len(shown) > 5 else ""
        notice = f"person:{value} matches {', '.join(shown[:5])}{more}. Type the full name to narrow it."
    return Picked(keys=keys, passages=passages, notes=notes, notice=notice)


def _messages(v, ids: set[int], keys: set[str], notes: dict[str, str]) -> tuple[set[int], Q]:
    from caseorg_core.chats.models import ChatMessage
    from caseorg_core.chats.services import people, visible
    from caseorg_core.correspondence.models import CorrespondenceParticipant
    from caseorg_core.correspondence.services import visibility
    from caseorg_core.correspondence.services.ingest import AREA

    from .dates import in_scope_messages

    emails = set(PartyIdentifier.objects.filter(party_id__in=ids, kind=PartyIdentifier.Kind.EMAIL).exclude(
        source=PartyIdentifier.Source.AI, verified=False).values_list("normalized", flat=True))
    who = Q(party_id__in=ids)
    for address in emails:
        who |= Q(address__iexact=address)
    rows = CorrespondenceParticipant.objects.filter(who, correspondence__in=visibility.messages(v.p)).values_list(
        "correspondence_id", "correspondence__evidence_item_id", "correspondence__evidence_item__area", "address",
        "party_id", "party_verified")
    items, sure, listed = set(), set(), set()
    for pk, item, area, address, party, verified in rows:
        items.add(item)
        if area == AREA:
            listed.add(pk)
        if (address or "").lower() in emails or (party in ids and verified):
            sure.add(pk)
    keys |= {f"correspondence:{pk}" for pk in listed}
    notes.update({f"correspondence:{pk}": UNCONFIRMED for pk in listed - sure})
    passages = item_passages(v.sc, items)

    sources = {s.id: s for s in visible.sources(v.p) if s.current_run_id}
    senders: dict[int, list[tuple[str, str]]] = defaultdict(list)
    if sources:
        for sid, links in people.parties_for(set(sources), set(sources), v.p).items():
            senders[sid] += [sender for sender, hit in links.items() if hit["party"] in ids]
    wrote = Q()
    for sid, found in senders.items():
        for name, phone in found:
            wrote |= Q(run_id=sources[sid].current_run_id, sender=name, phone=phone)
    if wrote:
        chat = in_scope_messages(v.sc, ChatMessage.objects.filter(wrote))
        items |= set(chat.order_by().values_list("run__version__evidence_item_id", flat=True).distinct())
        passages |= Q(pk__in=chat.order_by().values("block_id"))
    return items, passages


# ------------------------------------------------------------------ result rows for a filter without words


def rows(proceeding, ids: list[int]) -> list[dict]:
    roles = case_people.members(proceeding) if ids else {}
    return [
        {"kind": "person", "key": f"person:{p.id}", "id": p.id, "title": p.name, "excerpt": roles[p.id],
         "url": f"/c/{proceeding.code}/people?person={p.id}"}
        for p in Party.objects.filter(id__in=ids).order_by("name", "id") if p.id in roles
    ]


def mail_rows(proceeding, ids: list[int]) -> tuple[list[dict], set[int]]:
    """Message rows, oldest first, and the evidence items they stand for."""
    from caseorg_core.correspondence.services import search, visibility

    from . import providers

    found = visibility.mailbox(proceeding).filter(id__in=ids).select_related("evidence_item").prefetch_related(
        "participants").order_by("sent_at", "id")
    out, items = [], set()
    for message in found:
        row = providers.normalize_hit("correspondence", search.search_hit(proceeding, message, operator=True), ["filter"])
        if row is not None:
            out.append({**row, "match": ["filter"]})
            items.add(message.evidence_item_id)
    return out, items
