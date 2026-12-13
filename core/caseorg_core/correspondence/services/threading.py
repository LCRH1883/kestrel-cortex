"""Thread relationships from header evidence.

- In-Reply-To (or the last References id) gives the reply parent.
- A parent we do not hold becomes a placeholder link carrying its Message-ID;
  it is resolved automatically if that message is imported later.
- Branches (several replies to one parent) are simply several links: nothing
  is collapsed.
- Message-ID is advisory. Two messages with the same id are linked as
  related candidates and never merged.
- Subject/participant similarity only proposes a link (basis heuristic,
  unconfirmed) and never joins conversations.
- No self links; a reply link that would close a cycle is kept as a placeholder.
"""

import re

from django.db.models import Q

from ..models import Conversation, ConversationLink, EmailMessage

L = ConversationLink
PARENT_TYPES = [L.Type.REPLY, L.Type.FORWARD]
PREFIX = re.compile(r"^\s*((re|fw|fwd|aw|sv|wg|tr)\s*(\[\d+\])?\s*:\s*)+", re.IGNORECASE)
FORWARD = re.compile(r"^\s*(fw|fwd|wg|tr)\s*:", re.IGNORECASE)


def base_subject(subject: str) -> str:
    return " ".join(PREFIX.sub("", subject or "").split()).casefold()


def _ancestors(msg_id: int, limit: int = 1000) -> set[int]:
    seen: set[int] = set()
    frontier = [msg_id]
    while frontier and len(seen) < limit:
        rows = ConversationLink.objects.filter(
            source_id__in=frontier, type__in=PARENT_TYPES, target__isnull=False
        ).values_list("target_id", flat=True)
        frontier = [t for t in rows if t not in seen]
        seen.update(frontier)
    return seen


def _would_cycle(source: EmailMessage, target: EmailMessage) -> bool:
    return target.pk == source.pk or source.pk in _ancestors(target.pk)


def _same_area(msg: EmailMessage):
    return EmailMessage.objects.filter(
        correspondence__evidence_item__area=msg.correspondence.evidence_item.area,
    )


def link_message(msg: EmailMessage) -> None:
    subject = msg.correspondence.subject
    parent_ref = msg.in_reply_to or (msg.references[-1] if msg.references else "")
    link_type = L.Type.FORWARD if FORWARD.match(subject) and not msg.in_reply_to else L.Type.REPLY

    if parent_ref and parent_ref != msg.message_id and not msg.links_out.filter(basis=L.Basis.HEADER,
                                                                                 type=link_type).exists():
        candidates = list(_same_area(msg).filter(message_id=parent_ref).exclude(pk=msg.pk))
        if not candidates:
            L.objects.create(source=msg, target_reference=parent_ref, type=link_type, basis=L.Basis.HEADER,
                             note="Parent message is not in the collection")
        for cand in candidates:
            if _would_cycle(msg, cand):
                L.objects.create(source=msg, target_reference=parent_ref, type=link_type, basis=L.Basis.HEADER,
                                 note="Link not made: it would form a reply cycle")
                continue
            L.objects.create(
                source=msg, target=cand, target_reference=parent_ref, type=link_type, basis=L.Basis.HEADER,
                confidence=1.0 / len(candidates),
                note="" if len(candidates) == 1 else f"Message-ID shared by {len(candidates)} messages; candidate",
            )

    if msg.message_id:
        _resolve_waiting(msg)
        _same_id_candidates(msg)
    assign_conversation(msg)
    if not parent_ref:
        _propose_by_subject(msg)


def _resolve_waiting(msg: EmailMessage) -> None:
    """Links elsewhere that point at this message's id: fill placeholders, add duplicate-id candidates."""
    waiting = L.objects.filter(target_reference=msg.message_id, basis=L.Basis.HEADER,
                               type__in=PARENT_TYPES,
                               source__correspondence__evidence_item__area=msg.correspondence.evidence_item.area
                               ).exclude(source=msg).select_related("source")
    for link in waiting:
        if link.target_id == msg.pk:
            continue
        if _would_cycle(link.source, msg):
            continue
        if link.target_id is None and "cycle" not in link.note:
            link.target = msg
            link.note = ""
            link.save(update_fields=["target", "note"])
        elif link.target_id is not None and not L.objects.filter(source=link.source, target=msg,
                                                                 type=link.type).exists():
            L.objects.create(source=link.source, target=msg, target_reference=msg.message_id, type=link.type,
                             basis=L.Basis.HEADER, confidence=0.5,
                             note="Message-ID shared by several messages; candidate")
            L.objects.filter(pk=link.pk).update(confidence=0.5)


def _same_id_candidates(msg: EmailMessage) -> None:
    for other in _same_area(msg).filter(message_id=msg.message_id).exclude(pk=msg.pk):
        if L.objects.filter(Q(source=msg, target=other) | Q(source=other, target=msg), type=L.Type.RELATED).exists():
            continue
        same = other.native_version.blob_id == msg.native_version.blob_id
        L.objects.create(
            source=msg, target=other, target_reference=msg.message_id, type=L.Type.RELATED, basis=L.Basis.HEADER,
            confidence=1.0 if same else 0.5,
            note=("Same Message-ID and identical bytes (separate item)" if same
                  else "Same Message-ID but different content: kept as separate candidates"),
        )


def assign_conversation(msg: EmailMessage) -> Conversation:
    ids = [i for i in {msg.message_id, msg.in_reply_to, *msg.references} if i]
    query = Q(message_id__in=ids) if ids else Q(pk__in=[])
    if msg.message_id:
        query |= Q(in_reply_to=msg.message_id) | Q(references__contains=[msg.message_id])
    for ref in ([msg.in_reply_to] if msg.in_reply_to else []) + msg.references[:50]:
        query |= Q(references__contains=[ref]) | Q(in_reply_to=ref)
    related = _same_area(msg).filter(query).exclude(pk=msg.pk).exclude(conversation__isnull=True)
    conv_ids = sorted(set(related.values_list("conversation_id", flat=True)))
    if msg.conversation_id:
        conv_ids = sorted(set(conv_ids) | {msg.conversation_id})
    if not conv_ids:
        conv = Conversation.objects.create()
    else:
        conv = Conversation.objects.get(pk=conv_ids[0])
        others = conv_ids[1:]
        if others:
            _same_area(msg).filter(conversation_id__in=others).update(conversation=conv)
            Conversation.objects.filter(pk__in=others, messages__isnull=True).delete()
    if msg.conversation_id != conv.pk:
        msg.conversation = conv
        msg.save(update_fields=["conversation"])
    return conv


def _propose_by_subject(msg: EmailMessage) -> None:
    subject = msg.correspondence.subject
    if not PREFIX.match(subject or ""):
        return
    base = base_subject(subject)
    if not base:
        return
    mine = set(msg.correspondence.participants.values_list("address", flat=True)) - {""}
    candidates = (
        _same_area(msg).filter(correspondence__subject__icontains=base[:100])
        .exclude(pk=msg.pk)
        .select_related("correspondence")
    )
    sent = msg.correspondence.sent_at
    proposed = 0
    for cand in candidates[:200]:
        if base_subject(cand.correspondence.subject) != base:
            continue
        if sent and cand.correspondence.sent_at and cand.correspondence.sent_at > sent:
            continue
        theirs = set(cand.correspondence.participants.values_list("address", flat=True))
        if mine and not (mine & theirs):
            continue
        if _would_cycle(msg, cand) or L.objects.filter(source=msg, target=cand).exists():
            continue
        L.objects.create(
            source=msg, target=cand, type=L.Type.FORWARD if FORWARD.match(subject) else L.Type.REPLY,
            basis=L.Basis.HEURISTIC, confidence=0.3, confirmed=False,
            note="Proposed from subject and participants only; not established by headers",
        )
        proposed += 1
        if proposed >= 3:
            break
