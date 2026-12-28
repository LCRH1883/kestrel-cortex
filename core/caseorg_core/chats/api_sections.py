"""Named sections of private imports, and the chat timeline list.

- ``PATCH  proceedings/<code>/chats/reviews/<pk>/sections/<id>`` {name} renames a section.
- ``DELETE proceedings/<code>/chats/reviews/<pk>/sections/<id>`` restores its messages to the conversation.
- ``GET    proceedings/<code>/chats/index`` the chat timeline list: in time order, every Confidential / Ignored
  section and every piece of a private import filed as evidence (its bookmark back to the messages), across your
  private imports in this case, the case scope windows (api_scopes) and the "not for court" marks on the case's
  filed chats (kind "court", by name). Only the owner's imports; nothing about other users' imports.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import api_scopes
from .models import ChatMessage, ChatPrivilegeMark, ChatReview, ChatReviewBookmark, ChatReviewSection, ChatSource
from .services import marks as court
from .services import sections as svc
from .services import visible as chat_visible
from .services.private_timeline import local_time

PRIVATE = {"Cache-Control": "private, no-store"}


class Rename(serializers.Serializer):
    name = serializers.CharField(max_length=200, allow_blank=True)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
@transaction.atomic
def section(request, code, pk, section_id):
    draft = get_object_or_404(ChatReview.objects.defer("original").select_for_update(), owner=request.user,
                              proceeding__code=code, pk=pk)
    found = get_object_or_404(ChatReviewSection, review=draft, pk=section_id)
    if request.method == "PATCH":
        form = Rename(data=request.data)
        form.is_valid(raise_exception=True)
        svc.rename(found, form.validated_data["name"], request.user)
        return Response(svc.payload(found, {r["seq"]: r for r in draft.rows}), headers=PRIVATE)
    svc.restore(draft, found.seqs(), request.user)
    draft.revision += 1
    draft.save(update_fields=["marks", "revision"])
    return Response({"revision": draft.revision}, headers=PRIVATE)


def _span(rows: dict[int, dict], seqs) -> tuple:
    timed = sorted((at, s) for s in seqs if s in rows and (at := local_time(rows[s])[0]) is not None)
    return (timed[0][0], timed[-1][0], timed[0][1]) if timed else (None, None, min(seqs, default=None))


def _order(e):
    """Time order; a scope window "before …" (no start) sorts by its end, and first among equals."""
    at = e["start"] or (e["end"] if e["kind"] == "scope" else None)
    return (at is None, at.timestamp() if at else 0, e["kind"] != "scope", e["review"] or 0, e["key"])


def _court_marks(case) -> list[dict]:
    """Not-for-court marks in force on the newest visible version of each filed chat, where each is now."""
    newest: dict[int, int] = {}
    for vid, item in chat_visible.chat_versions(case).order_by("number").values_list("id", "evidence_item_id"):
        newest[item] = vid
    sources = {s.id: s for s in ChatSource.objects.filter(version_id__in=newest.values()).select_related(
        "version__evidence_item")}
    by_source: dict[int, list] = {}
    for m in ChatPrivilegeMark.objects.filter(source_id__in=sources, removed_at__isnull=True):
        by_source.setdefault(m.source_id, []).append(m)
    out = []
    for source_id, found in by_source.items():
        source = sources[source_id]
        item = source.version.evidence_item
        where: dict[int, set[int]] = {}
        for seq, ids in court.marked(source, source.current_run_id, found).items():
            for i in ids:
                where.setdefault(i, set()).add(seq)
        offset = timedelta(seconds=source.clock_offset_seconds)
        for m in found:
            seqs = where.get(m.id, set())
            words = court.runs_text(seqs) if seqs else "not in this reading"
            timed = list(ChatMessage.objects.filter(run_id=source.current_run_id, seq__in=seqs, sent_at__isnull=False)
                         .order_by("sent_at", "seq").values_list("sent_at", "seq"))
            out.append({"kind": "court", "key": f"court:{m.id}", "id": m.id, "review": None, "source": item.label,
                        "chat": source.title or item.title or item.label, "name": m.name,
                        "label": m.name or f"Not for court · {words}",
                        "count": len(seqs), "start": timed[0][0] + offset if timed else None,
                        "end": timed[-1][0] + offset if timed else None, "msg": timed[0][1] if timed else None,
                        "ranges": [list(r) for r in court.runs_of(seqs)]})
    return out


@api_view(["GET"])
def index(request, code):
    case = get_object_or_404(Proceeding, code=code)
    drafts = list(ChatReview.objects.defer("original").filter(owner=request.user, proceeding=case))
    entries = []
    for d in drafts:
        rows = {r["seq"]: r for r in d.rows}
        for s in d.sections.all():
            p = svc.payload(s, rows)
            entries.append({"kind": s.status, "key": f"section:{s.id}", "id": s.id, "review": d.id, "chat": d.name,
                            "label": p["label"], "name": s.name, "count": p["count"], "start": p["start"],
                            "end": p["end"], "msg": p["first_timed"] or (s.ranges[0][0] if s.ranges else None),
                            "ranges": s.ranges})
    visible = scope.all_visible_versions(case)
    marks = (ChatReviewBookmark.objects.filter(review__in=drafts, version__in=visible)
             .select_related("version__evidence_item", "review").only(
                 "review__name", "review__rows", "first_seq", "message_count", "ranges",
                 "version__number", "version__evidence_item__label", "version__evidence_item__title"))
    marks = list(marks)
    flags = scope.flags_for_items(case, [b.version.evidence_item for b in marks])
    rows_of = {d.id: {r["seq"]: r for r in d.rows} for d in drafts}
    for b in marks:
        item = b.version.evidence_item
        ranges = b.ranges or [[b.first_seq, b.first_seq]]
        seqs = {s for a, z in ranges for s in range(a, z + 1)}
        start, end, first = _span(rows_of[b.review_id], seqs)
        entries.append({"kind": "evidence", "key": f"evidence:{b.id}", "id": b.id, "review": b.review_id,
                        "chat": b.review.name, "label": item.title or item.label, "evidence": item.label,
                        "count": b.message_count, "start": start, "end": end, "msg": first, "ranges": ranges,
                        "flagged": bool(flags.get(item.id))})
    entries += api_scopes.index_entries(case)
    entries += _court_marks(case)
    entries.sort(key=_order)
    return Response({"entries": entries}, headers=PRIVATE)
