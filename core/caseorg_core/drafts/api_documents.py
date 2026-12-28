"""Notes and drafts: list, start blank or from a source, open, save, archive and restore."""

import re

from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import policy, services, wordfile
from .api_shared import (
    DOCX, KEY_RE, _blocked, _ctx, _document, _proceeding, _read_upload, _revision, _safe_title,
    document_payload, draft_url,
)
from .models import WorkingDocument


class BlankForm(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    format = serializers.ChoiceField(WorkingDocument.Format.choices, default="markdown")
    content = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False,
                                    max_length=services.MAX_CONTENT_CHARS)
    file = serializers.FileField(required=False)


@api_view(["GET", "POST"])
def drafts(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "POST":
        form = BlankForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        visible, ev = _ctx(request, proceeding)
        if data["format"] == DOCX:
            upload = data.get("file")
            if upload is not None:
                raw = _read_upload(upload)
                if isinstance(raw, Response):
                    return raw
                title = data.get("title", "").strip() or re.sub(r"\.docx$", "", upload.name or "", flags=re.I)
                built_data, text, origin = raw, wordfile.extract_text(raw), WorkingDocument.Origin.IMPORTED
            else:
                title = data.get("title", "").strip() or "Untitled draft"
                built = wordfile.blank(title)
                built_data, text, origin = built.data, built.text, WorkingDocument.Origin.BLANK
            doc = services.create_document(
                proceeding=proceeding, user=request.user, title=(title or "Untitled draft")[:300], content=text,
                origin=origin, document_format=DOCX, data=built_data,
            )
            return Response(document_payload(doc, doc.head, visible, ev), status=201)
        title = data.get("title", "").strip() or "Untitled note"
        doc = services.create_document(
            proceeding=proceeding, user=request.user, title=title, content=data.get("content", ""),
            origin=WorkingDocument.Origin.BLANK,
        )
        return Response(document_payload(doc, doc.head, visible, ev), status=201)

    qs = (
        WorkingDocument.objects.filter(proceeding=proceeding)
        .select_related("head__document")
        .annotate(link_count=Count("head__links", distinct=True))
        .order_by("-updated_at", "-id")  # Meta.ordering is ignored with GROUP BY
    )
    if request.query_params.get("include_notes") == "0":
        qs = qs.exclude(kind=WorkingDocument.Kind.NOTE)
    # Archived documents are hidden from the list; ?archived=1 lists only those.
    qs = qs.filter(archived_at__isnull=request.query_params.get("archived") != "1")
    ev = policy.Evaluator(request.user, proceeding)
    rows = []
    for d in qs:
        decision = ev.evaluate(d.head, policy.UI) if d.head_id else None
        rows.append({
            "id": d.id,
            "title": _safe_title(d.title, decision) if decision else d.title,
            "kind": d.kind,
            "format": d.format,
            "origin": d.origin,
            "privacy": d.privacy,
            "created_at": d.created_at,
            "updated_at": d.updated_at,
            "archived_at": d.archived_at,
            "head_revision": d.head.number if d.head_id else None,
            "link_count": d.link_count,
            "url": draft_url(code, d.id),
            "restricted": decision is not None and not decision.allowed,
            "approved_use": bool(decision and decision.approval is not None),
        })
    return Response(rows)


class FromSourceForm(serializers.Serializer):
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list)
    sources = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    label = serializers.CharField(required=False, max_length=30)
    version = serializers.IntegerField(required=False, min_value=1)
    pages = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False)
    whole = serializers.BooleanField(required=False, default=False)
    format = serializers.ChoiceField(WorkingDocument.Format.choices, default="markdown")
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    include_headings = serializers.BooleanField(required=False, default=True)


@api_view(["POST"])
def from_source(request: Request, code: str) -> Response:
    """Ordered anchors and/or page selections -> a private Markdown note or Word draft with backlinks."""
    proceeding = _proceeding(code)
    form = FromSourceForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    page_specs = list(data["sources"])
    if data.get("label"):
        page_specs.append({
            "label": data["label"], "version": data.get("version") or 1,
            "pages": data.get("pages") or [], "whole": data["whole"],
        })
    if not data["anchor_ids"] and not page_specs:
        return Response({"detail": "Choose at least one passage, page or source."}, status=400)

    visible, ev = _ctx(request, proceeding)
    try:
        sections = services.sections_for_anchors(proceeding, data["anchor_ids"], visible)
        for spec in page_specs:
            sections += services.sections_for_pages(proceeding, spec, visible)
    except services.SourceNotFound as exc:
        return Response({"detail": str(exc)}, status=404)

    title = (data.get("title") or "").strip() or services.default_title(sections)
    if data["format"] == DOCX:
        if title.startswith("Note from "):
            title = "Draft from " + title[len("Note from "):]
        built = wordfile.build_from_sections(title, sections, include_headings=data["include_headings"])
        doc = services.create_document(
            proceeding=proceeding, user=request.user, title=title, content=built.text,
            origin=WorkingDocument.Origin.FROM_SOURCE, links=built.links, document_format=DOCX, data=built.data,
        )
        return Response(document_payload(doc, doc.head, visible, ev), status=201)

    built = services.build_markdown(sections, include_headings=data["include_headings"])
    doc = services.create_document(
        proceeding=proceeding, user=request.user, title=title, content=built.content,
        origin=WorkingDocument.Origin.FROM_SOURCE, links=built.links,
    )
    return Response(document_payload(doc, doc.head, visible, ev), status=201)


@api_view(["GET"])
def draft_detail(request: Request, code: str, draft_id: int) -> Response:
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    head = _revision(doc, doc.head.number)
    return Response(document_payload(doc, head, *_ctx(request, proceeding)))


def _set_archived(request: Request, code: str, draft_id: int, archived: bool) -> Response:
    """Archive hides a document from the notes list; restore brings it back. Revisions are untouched."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(doc.head, policy.UI)
    if not decision.allowed:
        verb = "archived" if archived else "restored"
        return _blocked(decision, f"it cannot be {verb} while it is read-only")
    if archived and doc.archived_at is None:
        # A queryset update leaves updated_at (the last save) alone.
        WorkingDocument.objects.filter(pk=doc.pk).update(archived_at=timezone.now(), archived_by=request.user)
    elif not archived and doc.archived_at is not None:
        WorkingDocument.objects.filter(pk=doc.pk).update(archived_at=None, archived_by=None)
    doc = _document(proceeding, draft_id)
    return Response(document_payload(doc, _revision(doc, doc.head.number), visible, ev))


@api_view(["POST"])
def draft_archive(request: Request, code: str, draft_id: int) -> Response:
    return _set_archived(request, code, draft_id, archived=True)


@api_view(["POST"])
def draft_restore(request: Request, code: str, draft_id: int) -> Response:
    return _set_archived(request, code, draft_id, archived=False)


class SaveForm(serializers.Serializer):
    content = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=services.MAX_CONTENT_CHARS)
    parent_revision = serializers.IntegerField(min_value=1)
    idempotency_key = serializers.RegexField(KEY_RE)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)


class DocxSaveForm(serializers.Serializer):
    file = serializers.FileField()
    parent_revision = serializers.IntegerField(min_value=1)
    idempotency_key = serializers.RegexField(KEY_RE)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)


@api_view(["PUT"])
def draft_content(request: Request, code: str, draft_id: int) -> Response:
    """Save the editor's text (Markdown, JSON) or exported bytes (Word, multipart `file`).

    200 only after the revision is persisted; 409 keeps the submission as a branch.
    """
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(doc.head, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "it is read-only until the source is permitted again or its use is approved")
    if doc.format == DOCX:
        form = DocxSaveForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        raw = _read_upload(data["file"])
        if isinstance(raw, Response):
            return raw
        result = services.save_docx(
            document_id=doc.id, user=request.user, data=raw, parent_number=data["parent_revision"],
            idempotency_key=data["idempotency_key"], title=data.get("title"),
        )
    else:
        form = SaveForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        result = services.save_content(
            document_id=doc.id, user=request.user, content=data["content"],
            parent_number=data["parent_revision"], idempotency_key=data["idempotency_key"],
            title=data.get("title"),
        )
    doc.refresh_from_db()
    if result.conflict:
        noun = "draft" if doc.format == DOCX else "note"
        what = "document" if doc.format == DOCX else "text"
        return Response(
            {
                "detail": (
                    f"This {noun} changed elsewhere (now revision {result.head.number}). "
                    f"Your {what} was kept as revision {result.revision.number}."
                ),
                "head_revision": result.head.number,
                "saved_revision": result.revision.number,
                "replayed": result.replayed,
            },
            status=409,
        )
    payload = document_payload(doc, _revision(doc, result.revision.number), visible, ev)
    payload["replayed"] = result.replayed
    return Response(payload)
