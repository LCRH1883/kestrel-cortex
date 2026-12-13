"""Where one person appears in the chats of each case they are a person of (plan §10.4).

For every case the person belongs to (``case_people.members``), and every chat that case can see
(``visible.sources``, so documents.scope decides): the messages sent by senders who are that person, and how often
the person is named in message text. A chat still in the Inbox, or not permitted in the case, is never counted or
named, and a case the person is not a person of is not listed at all.

Who a sender is comes from ``people.parties_for``: a sender name you linked to the person, or a sender with the
person's verified number or account (``identities.link``). Nothing is matched here. Names in text are
``ChatMention`` rows of that case for that person: confirmed ones, and candidates still to review, counted apart;
rejected ones and names that fit several people are not counted.
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Max, Min
from django.db.models.functions import Substr

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, Proceeding

from ..models import ChatMention, ChatMessage, ChatParticipant
from . import people, visible

BY = {"mapping": "sender name you linked", "phone": "matched by phone number", "account": "matched by account"}
Status = ChatMention.Status


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _senders(party_id: int, sources, proceeding: Proceeding) -> dict[int, list[tuple[ChatParticipant, str]]]:
    """{source id: [(participant of the current reading, how it is linked)]} for senders who are this person."""
    ids = {s.id for s in sources}
    who = people.parties_for(ids, ids, proceeding=proceeding)
    runs = {s.current_run_id: s.id for s in sources if s.current_run_id}
    out: dict[int, list[tuple[ChatParticipant, str]]] = defaultdict(list)
    for p in ChatParticipant.objects.filter(run_id__in=list(runs)).order_by("-message_count", "name", "id"):
        known = who.get(runs[p.run_id], {})
        hit = known[(p.name, p.phone)] if (p.name, p.phone) in known else known.get((p.name, ""))
        if hit and hit["party"] == party_id:
            out[runs[p.run_id]].append((p, hit["by"]))
    return out


def _mentions(party_id: int, sources, proceeding: Proceeding) -> dict[int, dict[str, int]]:
    rows = (ChatMention.objects.filter(proceeding=proceeding, source__in=[s.id for s in sources], party_id=party_id,
                                       status__in=[Status.CONFIRMED, Status.CANDIDATE])
            .values_list("source_id", "status").annotate(n=Count("id")))
    out: dict[int, dict[str, int]] = defaultdict(lambda: {"confirmed": 0, "candidate": 0})
    for source_id, status, n in rows:
        out[source_id][status] = n
    return out


def _chat(source, senders: list[tuple[ChatParticipant, str]], named: dict[str, int]) -> dict:
    sent = ChatMessage.objects.filter(run_id=source.current_run_id, participant_id__in=[p.id for p, _ in senders])
    per_sender = dict(sent.values_list("participant_id").annotate(n=Count("id"))) if senders else {}
    span = sent.aggregate(first=Min("sent_at"), last=Max("sent_at")) if senders else {"first": None, "last": None}
    months = (sent.exclude(sent_local="").annotate(month=Substr("sent_local", 1, 7)).values_list("month")
              .annotate(n=Count("id")).order_by("month")) if senders else []
    item = source.version.evidence_item
    return {
        "label": item.label, "title": source.title or item.label, "platform": source.platform,
        "platform_label": source.get_platform_display(),
        "messages": sum(per_sender.values()), "first_at": _iso(span["first"]), "last_at": _iso(span["last"]),
        "senders": [{"name": p.name, "phone": p.phone, "messages": per_sender.get(p.id, 0), "by": by,
                     "by_label": BY.get(by, by)} for p, by in senders],
        "mentions": {"confirmed": named["confirmed"], "candidate": named["candidate"]},
        "months": [{"month": month, "messages": n} for month, n in months],
    }


def for_case(party_id: int, proceeding: Proceeding) -> list[dict]:
    """The chats this case can see in which the person sent a message or is named."""
    sources = [s for s in visible.sources(proceeding) if s.current_run_id]
    if not sources:
        return []
    senders = _senders(party_id, sources, proceeding)
    named = _mentions(party_id, sources, proceeding)
    chats = [_chat(s, senders.get(s.id, []), named[s.id]) for s in sources if s.id in senders or s.id in named]
    return sorted(chats, key=lambda c: (c["first_at"] or "9999", c["label"]))


def for_person(party: Party, *, proceeding: Proceeding | None = None) -> dict:
    """Appearances by case, for the cases the person is a person of; cases with no appearance are still listed.
    When ``proceeding`` is given, only that proceeding is evaluated and returned."""
    cases = []
    proceedings = [proceeding] if proceeding is not None else list(Proceeding.objects.order_by("code"))
    for proc in proceedings:
        role = case_people.members(proc).get(party.id)
        if role is None:
            continue
        chats = for_case(party.id, proc)
        cases.append({
            "code": proc.code, "label": proc.label or proc.title or proc.code,
            "role": role, "chats": chats,
            "messages": sum(c["messages"] for c in chats),
            "mentions": {k: sum(c["mentions"][k] for c in chats) for k in ("confirmed", "candidate")},
        })
    return {"party": {"id": party.id, "name": party.name}, "cases": cases}
