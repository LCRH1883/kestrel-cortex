"""Saved chat groups: the name someone gave to chats that are one conversation, or the note that they are not.

A group belongs to one proceeding and is only a label: no chat, original or parse row changes. Every chat is
resolved through the proceeding's visible chats (``visible.sources``) by its evidence item, so a chat the
proceeding can't see is never named or counted, even while a member row for it still exists.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count

from caseorg_core.cases.models import Proceeding

from ..models import ChatAssistRun, ChatGroup, ChatGroupMember, ChatSource
from . import grouping, groups, visible

ORIGINS = ("local", "ai", "manual")


class GroupError(ValueError):
    pass


def _saved(proceeding: Proceeding, sources: list[ChatSource]) -> list[tuple[ChatGroup, list[ChatSource]]]:
    """Each group of the proceeding with the visible chats of its members, by label."""
    by_item = {s.version.evidence_item_id: s for s in sources}
    out = []
    for g in ChatGroup.objects.filter(proceeding=proceeding).prefetch_related("members__source__version"):
        chats = {by_item[m.source.version.evidence_item_id].id: by_item[m.source.version.evidence_item_id]
                 for m in g.members.all() if m.source.version.evidence_item_id in by_item}
        out.append((g, sorted(chats.values(), key=lambda s: s.version.evidence_item.label)))
    return out


def group_out(g: ChatGroup, chats: list[ChatSource]) -> dict:
    return {"id": g.id, "label": g.label, "note": g.note, "same": g.same, "origin": g.origin,
            "created_at": g.created_at, "chats": [groups.chat_row(s) for s in chats]}


def listing(proceeding: Proceeding, with_candidates: bool = True) -> dict:
    """Saved groups, the chats said not to be the same, and (unless skipped) what the local check suggests now."""
    sources = visible.sources(proceeding)
    saved = _saved(proceeding, sources)
    out = {"chats": len(sources),
           "groups": [group_out(g, chats) for g, chats in saved if g.same],
           "separate": [group_out(g, chats) for g, chats in saved if not g.same and len(chats) > 1]}
    if not with_candidates:
        return out
    same = [(g, {s.id for s in chats}) for g, chats in saved if g.same]
    apart = [{s.id for s in chats} for g, chats in saved if not g.same]
    found = []
    for c in groups.candidates([s for s in sources if s.current_run_id], apart):
        ids = {row["source"] for row in c["chats"]}
        if any(ids <= members for _g, members in same):
            continue  # already saved as one group
        partly = next((g for g, members in same if ids & members), None)
        found.append({**c, "extends": {"id": partly.id, "label": partly.label} if partly else None})
    return {**out, "candidates": found}


@transaction.atomic
def save(*, proceeding: Proceeding, labels: list[str], label: str, note: str = "", same: bool = True,
         origin: str = "local", run_id: str = "", user=None) -> dict:
    """Name these chats as one conversation (``same``), or record that they are not.

    A chat is in one conversation at a time: saving it in a group takes it out of an earlier one, and a group left
    with fewer than two chats is removed. A decision the other way about the same chats is replaced.
    """
    by_label = {s.version.evidence_item.label: s for s in visible.sources(proceeding)}
    wanted = list(dict.fromkeys(labels))
    if any(x not in by_label for x in wanted):
        raise GroupError("One of these chats is not in this case.")
    if len(wanted) < 2:
        raise GroupError("Choose at least two chats.")
    label = label.strip()
    if same and not label:
        raise GroupError("Give the group a name.")
    if run_id and not ChatAssistRun.objects.filter(run_id=run_id, proceeding=proceeding, kind=grouping.KIND).exists():
        raise GroupError("That AI answer is not in this case.")
    chosen = [by_label[x] for x in wanted]
    items = [s.version.evidence_item_id for s in chosen]
    earlier = ChatGroupMember.objects.filter(group__proceeding=proceeding, source__version__evidence_item_id__in=items)
    if same:
        touched = set(earlier.filter(group__same=True).values_list("group_id", flat=True))
        earlier.filter(group__same=True).delete()
        (ChatGroup.objects.filter(id__in=touched).annotate(n=Count("members")).filter(n__lt=2)).delete()
    # The opposite decision about two or more of these chats no longer stands.
    opposite = (earlier.filter(group__same=not same).values("group_id").annotate(n=Count("source", distinct=True))
                .filter(n__gte=2).values_list("group_id", flat=True))
    ChatGroup.objects.filter(id__in=list(opposite), same=not same).delete()
    group = ChatGroup.objects.create(proceeding=proceeding, label=label[:200], note=note.strip(), same=same,
                                     origin=origin if origin in ORIGINS else "manual", ai_run_id=run_id,
                                     created_by=user)
    ChatGroupMember.objects.bulk_create([ChatGroupMember(group=group, source=s) for s in chosen])
    return group_out(group, sorted(chosen, key=lambda s: s.version.evidence_item.label))


def remove(proceeding: Proceeding, group_id: int) -> bool:
    """Remove the label; the chats stay as they are. False when the proceeding has no such group."""
    return bool(ChatGroup.objects.filter(proceeding=proceeding, id=group_id).delete()[0])
