"""The review list of names found in chat text (``ChatMention``), and your decisions on it.

Only mentions in chats the proceeding can see are listed or decided (documents.scope through ``visible``): a
mention in a chat that is still in the Inbox or not permitted in this case is never shown. Each mention is shown
in the chat's current reading, found again by the sha256 of the message's original bytes; a message that is no
longer in the current reading is listed with its old number and no text.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from caseorg_core.cases import case_people
from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding

from ..models import ChatMention, ChatMentionDecision, ChatMessage, ChatSource
from . import people
from .visible import chat_versions

CONTEXT = 70
PER_PERSON = 200
Status = ChatMention.Status


class MentionError(ValueError):
    pass


def _visible(proceeding: Proceeding):
    sources = ChatSource.objects.filter(version__in=chat_versions(proceeding))
    return ChatMention.objects.filter(proceeding=proceeding, source__in=sources)


def _snippet(text: str, start: int, end: int) -> dict:
    a, b = max(0, start - CONTEXT), min(len(text), end + CONTEXT)
    return {"before": ("…" if a else "") + text[a:start], "name": text[start:end],
            "after": text[end:b] + ("…" if b < len(text) else "")}


def _messages(mentions: list[ChatMention]) -> dict[tuple[int, str], ChatMessage]:
    """The current reading's message for each (source, raw_sha256)."""
    wanted = defaultdict(set)
    runs = {}
    for m in mentions:
        wanted[m.source.current_run_id].add(m.raw_sha256)
        runs[m.source.current_run_id] = m.source_id
    out = {}
    for run_id, shas in wanted.items():
        if run_id is None:
            continue
        for msg in ChatMessage.objects.filter(run_id=run_id, raw_sha256__in=shas).only(
                "seq", "raw_sha256", "body_text", "sender", "phone", "sent_local", "run_id"):
            out[(runs[run_id], msg.raw_sha256)] = msg
    return out


def _row(m: ChatMention, msg: ChatMessage | None, names: dict) -> dict:
    version = m.source.version
    row = {"id": m.id, "label": version.evidence_item.label, "version": version.number, "chat": m.source.title,
           "generation": m.source.current_run.generation if msg else None,
           "platform": m.source.platform, "seq": msg.seq if msg else m.seq, "current": msg is not None,
           "raw_name": m.raw_name, "status": m.status, "status_label": m.get_status_display(),
           "method": m.method, "method_label": m.get_method_display(), "possible": m.possible}
    if msg is not None:
        text = msg.body_text or ""
        same = text[m.start:m.end].casefold() == m.raw_name.casefold()
        row.update(sent_local=msg.sent_local, sender=people.shown(names.get(m.source_id, {}), msg.sender, msg.phone),
                   text=_snippet(text, m.start, m.end) if same else None)
    return row


def _key(party_id, method: str, term: str) -> tuple[str, str]:
    if party_id:
        return ("person", str(party_id))
    if method == ChatMention.Method.KNOWN_NAME:
        return ("several", "")  # a recorded name of more than one person
    return ("new", term)  # proposed (by an AI) and not recorded for anyone yet


def listing(proceeding: Proceeding, *, status: str = "", party: int | None = None) -> dict:
    """Mentions grouped by person, then names that fit several people, then new names (one group per name), with
    counts by status."""
    qs = _visible(proceeding)
    counts = defaultdict(lambda: {s: 0 for s in Status.values})
    for pid, method, term, st, n in _count(qs):
        counts[_key(pid, method, term)][st] += n
    if status:
        qs = qs.filter(status=status)
    if party is not None:
        qs = qs.filter(party_id__in=with_merged([party])) if party else qs.filter(party=None)
    qs = qs.select_related("source__version__evidence_item", "source__current_run").order_by("party_id", "source_id", "seq", "start")
    grouped: dict[tuple[str, str], list[ChatMention]] = defaultdict(list)
    for m in qs:
        k = _key(m.party_id, m.method, m.term)
        if len(grouped[k]) < PER_PERSON:
            grouped[k].append(m)
    shown = [m for ms in grouped.values() for m in ms]
    messages = _messages(shown)
    names = people.names_for({m.source_id for m in shown}, proceeding=proceeding)
    party_names = dict(Party.objects.filter(id__in=[int(k[1]) for k in counts if k[0] == "person"])
                       .values_list("id", "name"))
    order = {"person": 0, "several": 1, "new": 2}

    def sort_key(k):
        return (order[k[0]], (party_names.get(int(k[1]), "") if k[0] == "person" else k[1]).casefold())

    groups = []
    for k in sorted(counts, key=sort_key):
        ms = grouped.get(k, [])
        group = {"key": ":".join(k), "kind": k[0], "term": k[1] if k[0] == "new" else "",
                 "party": {"id": int(k[1]), "name": party_names.get(int(k[1]), "")} if k[0] == "person" else None,
                 "counts": counts[k], "total": sum(counts[k].values()),
                 "mentions": [_row(m, messages.get((m.source_id, m.raw_sha256)), names) for m in ms]}
        if k[0] == "new":
            group["name"], group["note"] = _new_name(proceeding, k[1])
        groups.append(group)
    return {"groups": groups, "parties": people.party_choices(proceeding), "can_add_person": case_people.can_add(),
            "statuses": [{"value": v, "label": label} for v, label in Status.choices]}


def _new_name(proceeding: Proceeding, term: str) -> tuple[str, str]:
    """The commonest way a new name is written, and the first thing an AI said about who it is."""
    rows = _visible(proceeding).filter(party__isnull=True, term=term).exclude(method=ChatMention.Method.KNOWN_NAME)
    written = Counter(rows.values_list("raw_name", flat=True))
    note = rows.exclude(note="").values_list("note", flat=True).first() or ""
    return (written.most_common(1)[0][0] if written else term), note


def _count(qs):
    return qs.values_list("party_id", "method", "term", "status").annotate(n=Count("id")).order_by()


@transaction.atomic
def decide(*, proceeding: Proceeding, ids: list[int], status: str, party: int | None, user) -> int:
    """Confirm, reject or reopen mentions. Confirming one that fits several people needs the person."""
    if status not in Status.values:
        raise MentionError("Choose confirmed, rejected or candidate.")
    if party is not None and not case_people.is_member(proceeding, party):
        raise MentionError("Choose a person of this case.")
    rows = list(_visible(proceeding).filter(id__in=ids).select_for_update())
    if len(rows) != len(set(ids)):
        raise MentionError("Some of these mentions are not in this case's chats.")
    now = timezone.now()
    for m in rows:
        chosen = party if party is not None else m.party_id
        if status == Status.CONFIRMED and chosen is None:
            raise MentionError(f'"{m.raw_name}" fits more than one person: choose who it is.')
        m.party_id, m.status = chosen, status
        m.decided_by, m.decided_at = (user if user and user.is_authenticated else None), now
        m.save(update_fields=["party", "status", "decided_by", "decided_at"])
        ChatMentionDecision.objects.create(mention=m, status=status, party_id=chosen, decided_by=m.decided_by)
    return len(rows)


NAME_ACTIONS = ("person", "alias", "reject")


@transaction.atomic
def resolve_name(*, proceeding: Proceeding, term: str, action: str, party: int | None, user) -> dict:
    """Decide a new name everywhere it was proposed in this case's chats: make it a person of the case, record it
    as an alias of one, or reject it (it is then not proposed again)."""
    if action not in NAME_ACTIONS:
        raise MentionError("Choose person, alias or reject.")
    rows = _visible(proceeding).filter(party__isnull=True, term=term).exclude(method=ChatMention.Method.KNOWN_NAME)
    ids = list(rows.exclude(status=Status.REJECTED if action != "reject" else "").values_list("id", flat=True))
    if not ids:
        raise MentionError("This name isn't waiting for a decision in this case.")
    name, _ = _new_name(proceeding, term)
    if action == "reject":
        return {"decided": decide(proceeding=proceeding, ids=ids, status=Status.REJECTED, party=None, user=user)}
    if action == "person":
        try:
            person, recorded = case_people.create_mentioned_person(proceeding=proceeding, name=name, user=user,
                                                                   note="Named in chat messages")
        except case_people.CannotAdd as exc:
            raise MentionError(str(exc)) from None
        party = person.id
    else:
        if party is None or not case_people.is_member(proceeding, party):
            raise MentionError("Choose a person of this case.")
        case_people.add_name_identifier(proceeding=proceeding, party_id=party, kind=PartyIdentifier.Kind.ALIAS,
                                        value=name, source=PartyIdentifier.Source.AI, verified=True,
                                        note="Named in chat messages")  # False: already an alias of theirs
        recorded = f"{name}: alias of {Party.objects.get(id=party).name}"
    n = decide(proceeding=proceeding, ids=ids, status=Status.CONFIRMED, party=party, user=user)
    return {"decided": n, "party": party, "recorded": recorded}
