"""One immutable text-only PDF for exact message selections from multiple chats."""

import hashlib
import io
import json

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMessage, ChatReview, ChatReviewBookmark, ChatSource
from caseorg_core.chats.services import marks, visible
from caseorg_core.chats.services.pdf_base import ChatPdf
from caseorg_core.documents import intake, scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy
from caseorg_core.sync.labels import NoLabelBlock

from .chat_exhibit import MAX_MESSAGES, ExhibitError
from .models import ChatExhibit, ChatExhibitSource


class Selection(serializers.Serializer):
    key = serializers.RegexField(r"^[rf][1-9][0-9]{0,17}$")
    reading = serializers.IntegerField(min_value=0)
    seqs = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2147483647),
                                 allow_empty=False, max_length=MAX_MESSAGES)


class Collection(serializers.Serializer):
    groups = Selection(many=True, allow_empty=False, max_length=MAX_MESSAGES)
    title = serializers.CharField(max_length=200, required=False)
    preview = serializers.CharField(max_length=64, required=False)

    def validate(self, data):
        groups = data["groups"]
        if len({g["key"] for g in groups}) != len(groups):
            raise serializers.ValidationError("Send each conversation once.")
        if sum(len(g["seqs"]) for g in groups) > MAX_MESSAGES:
            raise serializers.ValidationError(f"Choose up to {MAX_MESSAGES} messages.")
        if "preview" in data and not data.get("title"):
            raise serializers.ValidationError("Enter an evidence name.")
        return data


def _private(case, user, pk, reading, seqs):
    draft = get_object_or_404(ChatReview.objects.select_for_update().defer("original"),
                              proceeding=case, owner=user, pk=pk)
    if draft.revision != reading or any(str(i) in draft.marks for i in seqs):
        raise ExhibitError("A private chat changed or contains blocked messages. Review the selection again.", 409)
    rows = [{"seq": r["seq"], "time": r["time"], "sender": r["sender"], "body": r["body"]}
            for r in draft.rows if r["seq"] in seqs and r.get("sender") and r.get("kind") != "system"]
    return draft, {"source": "Private import", "name": draft.name, "sha256": draft.digest,
                   "messages": rows, "total": len(draft.rows)}


def _filed(case, user, pk, reading, seqs):
    source = get_object_or_404(ChatSource.objects.select_for_update(of=("self",)).select_related(
        "version__evidence_item", "version__blob", "current_run"), pk=pk, version__in=visible.chat_versions(case))
    version = source.version
    run = source.current_run
    if not run or run.generation != reading:
        raise ExhibitError("A chat was read again. Refresh and choose the messages again.", 409)
    decision = policy.decide(user, case, version=version, destination=policy.EXPORT_SHARED)
    if (policy.privilege_block(case, version=version) or scope.flags_for(case, version.evidence_item)
            or (not decision.allowed and decision.reason_code != policy.NOT_SHAREABLE)
            or policy.marked_messages(source, run_id=run.id, seqs=seqs)):
        raise ExhibitError("This selection contains restricted messages or a protected chat.", 409)
    messages = ChatMessage.objects.filter(run=run, seq__in=seqs, participant_id__isnull=False).exclude(kind="system")
    rows = [{"seq": m.seq, "time": m.sent_raw, "sender": m.sender, "body": m.body_text}
            for m in messages.order_by("seq")]
    item = version.evidence_item
    return source, {"source": f"{item.label} · version {version.number} · reading {reading}",
                    "name": source.title or item.title, "sha256": version.blob.sha256,
                    "messages": rows, "total": source.message_count}


class CollectionPdf(ChatPdf):
    def footer(self):
        self.set_y(-13)
        self.set_font(self.body, "", 8)
        self.cell(0, 5, f"Selected chat messages   /   {self.page_no()}", align="R")

    def line(self, text, size=10, bold=False):
        self.set_font(self.body, "B" if bold else "", size)
        self.multi_cell(0, size * .52, self.clean(text), new_x="LMARGIN", new_y="NEXT")


def _render(title, sections):
    pdf = CollectionPdf(orientation="P", margin=16, bottom=18)
    pdf.set_title(title)
    for index, section in enumerate(sections, 1):
        pdf.add_page()
        pdf.line(title, 15, True)
        pdf.line(f"Chat {index} of {len(sections)} · {section['source']} · {section['name']}", 11, True)
        pdf.line(f"Source SHA-256   {section['sha256']}", 8)
        pdf.line("Selected text in source order. Times as exported. Attachments excluded.", 9)
        previous = 0
        for row in section["messages"]:
            pdf.ln(3)
            if row["seq"] != previous + 1:
                pdf.line("[Messages omitted]", 8)
            pdf.line(f"#{row['seq']}   {row['time']}   {row['sender']}", 9, True)
            pdf.line(row["body"])
            previous = row["seq"]
        if previous < section["total"]:
            pdf.line("[Messages omitted]", 8)
    return bytes(pdf.output()), pdf.page_no()


def _save(case, user, title, token, sections, origins):
    content, pages = _render(title, sections)
    result = intake.import_file(user=user, proceeding=case, request_id=token, stream=io.BytesIO(content),
                                filename=f"selected-chats-{token[:10]}.pdf", kind=DocumentVersion.Kind.PDF,
                                media_type="application/pdf", synthetic=case.is_synthetic,
                                meta=intake.ImportMeta(title=title))
    version = get_object_or_404(scope.all_visible_versions(case), pk=result.version.pk)
    parts, sources = [], []
    for origin, section in zip(origins, sections, strict=True):
        numbers = [row["seq"] for row in section["messages"]]
        ranges = marks.runs_of(numbers)
        if isinstance(origin, ChatReview):
            ChatReviewBookmark.objects.get_or_create(
                review=origin, version=version, defaults={"first_seq": numbers[0], "message_count": len(numbers),
                                                         "ranges": ranges})
        else:
            for a, b in ranges:
                generation = origin.current_run.generation
                parts.append(ChatExhibitSource(source_version=origin.version, generation=generation,
                                               from_seq=a, to_seq=b))
                sources.append({"label": origin.version.evidence_item.label, "version": origin.version.number,
                                "sha256": section["sha256"], "generation": generation,
                                "from_seq": a, "to_seq": b, "messages": b - a + 1, "layer": None})
    if parts and not ChatExhibit.objects.filter(version=version).exists():
        exhibit = ChatExhibit.objects.create(
            proceeding=case, evidence_item=version.evidence_item, version=version, title=title,
            pdf_sha256=version.blob.sha256, pages=pages, created_by=user, sources=sources,
            facts={"media_links": [[] for _ in parts], "translations": False, "files": 0})
        for part in parts:
            part.exhibit = exhibit
        ChatExhibitSource.objects.bulk_create(parts)
    return version.evidence_item.label


@api_view(["POST"])
@transaction.atomic
def chat_collection(request, code):
    case = get_object_or_404(Proceeding, code=code)
    form = Collection(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    sections, origins = [], []
    try:
        for group in sorted(data["groups"], key=lambda g: g["key"]):
            key, seqs = group["key"], set(group["seqs"])
            resolve = _private if key.startswith("r") else _filed
            origin, section = resolve(case, request.user, int(key[1:]), group["reading"], seqs)
            if len(section["messages"]) != len(seqs):
                raise ExhibitError("A selected message is unavailable. Refresh and select again.", 409)
            origins.append(origin)
            sections.append(section)
        fingerprint = json.dumps([case.pk, request.user.pk, data["groups"], sections], sort_keys=True)
        digest = hashlib.sha256(fingerprint.encode()).hexdigest()
        if "preview" not in data:
            return Response({"sections": sections, "preview": digest}, headers={"Cache-Control": "private, no-store"})
        if data["preview"] != digest:
            raise ExhibitError("The selection has changed. Preview it again before filing.", 409)
        token = hashlib.sha256((digest + data["title"]).encode()).hexdigest()
        label = _save(case, request.user, data["title"], token, sections, origins)
        return Response({"label": label}, status=201)
    except ExhibitError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    except NoLabelBlock as exc:
        transaction.set_rollback(True)
        return Response({"detail": str(exc)}, status=409)
