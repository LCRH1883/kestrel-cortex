"""Private chat staging, independent of indexed documents and filed chat sources."""

import hashlib
import io
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.db import transaction
from django.db.models import F, Func, IntegerField
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import intake, scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync.labels import NoLabelBlock

from .api_colours import review_people
from .models import ChatReview, ChatReviewBookmark, DateOrder
from .parsers import dates, engine, profiles
from .services import parse
from .services import sections as section_svc
from .services.marks import runs_of
from .services.sources import ChatFileError, open_chat_file

LIMIT = 16 * 1024 * 1024


class Upload(serializers.Serializer):
    file = serializers.FileField(max_length=255)
    order = serializers.ChoiceField(choices=DateOrder.choices, default="", allow_blank=True)


class Change(serializers.Serializer):
    title = serializers.CharField(required=False, max_length=300, allow_blank=True)
    revision = serializers.IntegerField(min_value=0)
    action = serializers.ChoiceField(choices=["ignore", "confidential", "restore", "preview", "file"])
    name = serializers.CharField(required=False, max_length=200, allow_blank=True, default="")
    selection = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)
    include = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list,
                                    max_length=1000, help_text="Confidential sections ticked to go into evidence")


@api_view(["GET", "POST"])
def reviews(request, code):
    case = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        # Keep the sidebar independent of transcript size. Never send text or sender previews.
        items = ChatReview.objects.filter(owner=request.user, proceeding=case).order_by("-pk").values(
            "id", "name", count=Func(F("rows"), function="jsonb_array_length", output_field=IntegerField()),
            first_day=F("rows__0__day"), last_day=F("rows__-1__day"),
        )
        return Response(list(items), headers={"Cache-Control": "private, no-store"})

    form = Upload(data=request.data)
    form.is_valid(raise_exception=True)
    upload = form.validated_data["file"]
    if upload.size > LIMIT:
        return Response({"detail": "Choose a transcript under 16 MiB."}, status=413)
    raw = upload.read()
    try:
        with NamedTemporaryFile(delete_on_close=False) as tmp:
            tmp.write(raw)
            tmp.close()  # Windows cannot open it a second time while it is open here
            chat = open_chat_file(Path(tmp.name))
        if len(chat.data) > LIMIT:
            return Response({"detail": "Transcript exceeds 16 MiB."}, status=413)
        key, _ = parse.sniff(chat.data)
        result = engine.parse(chat.data, profiles.BUILT_IN[key], engine.Options(date_order=form.validated_data["order"]))
    except (ChatFileError, parse.NotRecognised, dates.BadTimestamp) as exc:
        return Response({"detail": str(exc)}, status=400)
    if result.date_decision and result.date_decision.ambiguous:
        return Response({"detail": "Check the export and choose its date order before importing."}, status=400)
    if not result.messages or result.unrecognised or any("\x00" in m.body + m.sender + m.sent_raw for m in result.messages):
        return Response({"detail": "Could not read all lines. Check the transcript format."}, status=400)
    day_lines = profiles.BUILT_IN[key].get("day_line")
    rows = [{"seq": m.seq, "time": f"{m.raw_date} {m.sent_raw}" if day_lines else m.sent_raw, "day": m.local.date().isoformat() if m.local else "",
             "phone": m.phone, "handle": m.handle, "clock": m.raw_time, "direction": m.direction, "kind": m.kind,
             "sender": m.sender, "body": m.body} for m in result.messages]
    draft = ChatReview.objects.create(owner=request.user, proceeding=case, name=upload.name,
                                      original=raw, digest=hashlib.sha256(raw).hexdigest(), rows=rows)
    return Response({"id": draft.pk}, status=201)


def transcript(draft, rows):
    lines = ["Reviewed chat transcript", f"Source SHA-256: {draft.digest}",
             f"{len(rows)} of {len(draft.rows)} messages (source order)", ""]
    previous = 0
    for row in rows:
        seq = row["seq"]
        if seq != previous + 1:
            lines.append("    […] Messages omitted")
        lines.append(f"    #{seq} {row['time']} {row['sender']}")
        lines.extend("    " + line for line in row["body"].splitlines())
        previous = seq
    if previous != draft.rows[-1]["seq"]:
        lines.append("    […] Messages omitted")
    return "\n".join(lines).encode()


@api_view(["GET", "POST"])
@transaction.atomic
def review(request, code, pk):
    drafts = ChatReview.objects.defer("original")
    if request.method == "POST":
        drafts = drafts.select_for_update()
    draft = get_object_or_404(drafts, owner=request.user, proceeding__code=code, pk=pk)
    if request.method == "GET":
        visible = scope.all_visible_versions(draft.proceeding)
        links = draft.bookmarks.filter(version__in=visible).select_related("version__evidence_item")
        by_seq = {r["seq"]: r for r in draft.rows}
        flags = scope.flags_for_items(draft.proceeding, [b.version.evidence_item for b in links])
        filed = [{"label": b.version.evidence_item.label, "title": b.version.evidence_item.title,
                  "ranges": b.ranges or [[b.first_seq, b.first_seq]]} for b in links if not flags.get(b.version.evidence_item_id)]
        return Response({"filed": filed, **review_people(draft), "name": draft.name, "revision": draft.revision,
                         "rows": draft.rows, "marks": draft.marks,
                         "sections": [section_svc.payload(x, by_seq) for x in draft.sections.all()]}, headers={"Cache-Control": "private, no-store"})
    form = Change(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if draft.revision != data["revision"]:
        return Response({"detail": "Review changed. Refresh and select again."}, status=409)
    selected = set(data["selection"])
    rows = [r for r in draft.rows if r["seq"] in selected]
    if len(rows) != len(selected):
        return Response({"detail": "Unknown message."}, status=400)
    action = data["action"]
    keys = [str(r["seq"]) for r in rows]
    if action in ("preview", "file"):
        try:
            picked = section_svc.chosen(draft, selected, set(data["include"]))
        except section_svc.SectionChoice as exc:
            return Response({"detail": str(exc)}, status=409)
        content = transcript(draft, rows)
        if action == "preview":
            return Response({"text": content.decode(), "confidential": sum(len(v) for v in picked.values())},
                            headers={"Cache-Control": "no-store"})
        title = data.get("title") or f"Chat {pk} · {len(rows)} messages"
        token = hashlib.sha256(f"{draft.pk}:{draft.revision}:{title}\0".encode() + content).hexdigest()
        try:
            result = intake.import_file(user=request.user, proceeding=draft.proceeding, request_id=token,
                                        stream=io.BytesIO(content), filename=f"chat-{pk}-{token[:8]}.md",
                                        kind=DocumentVersion.Kind.MARKDOWN, media_type="text/markdown",
                                        meta=intake.ImportMeta(title=title))
        except NoLabelBlock as exc:
            return Response({"detail": str(exc)}, status=409)
        item = get_object_or_404(scope.visible_items(draft.proceeding), pk=result.version.evidence_item_id)
        ChatReviewBookmark.objects.update_or_create(
            version=result.version, review=draft, defaults={"first_seq": rows[0]["seq"], "message_count": len(rows),
                                                            "ranges": runs_of(selected)},
        )
        if picked and not result.replayed:  # a retried request files nothing new, so logs nothing new
            section_svc.log_filed(picked, item.label, request.user)
            audit.record(request.user, actions.CHAT_CONFIDENTIAL_FILED, target=item, detail={
                "review": draft.pk, "sections": sorted(x.id for x in picked),
                "messages": sum(len(v) for v in picked.values())})
        return Response({"label": item.label})
    if action != "restore" and any(k in draft.marks for k in keys):
        return Response({"detail": "Selection contains blocked messages."}, status=409)
    if action == "restore":
        section_svc.restore(draft, selected, request.user)
    else:
        section_svc.mark(draft, selected, action, request.user, data["name"])
    draft.revision += 1
    draft.save(update_fields=["marks", "revision"])
    return Response({"revision": draft.revision})


@api_view(["GET"])
def bookmark(request, code, label):
    case = get_object_or_404(Proceeding, code=code)
    versions = scope.all_visible_versions(case).filter(evidence_item__label=label)
    links = ChatReviewBookmark.objects.filter(
        review__owner=request.user, review__proceeding=case, version__in=versions,
    ).select_related("review").only("review__name", "first_seq", "message_count", "ranges").order_by("pk")
    rows = [{"review": b.review_id, "msg": b.first_seq, "count": b.message_count, "name": b.review.name,
             "ranges": b.ranges or [[b.first_seq, b.first_seq]]} for b in links]
    if request.query_params.get("all") == "1":
        return Response({"links": rows}, headers={"Cache-Control": "private, no-store"})
    return Response({k: rows[0][k] for k in ("review", "msg", "count")} if rows else {},
                    headers={"Cache-Control": "private, no-store"})
