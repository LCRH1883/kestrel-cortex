"""Notes and drafts API. Every route is scoped to the proceeding in the URL.

A draft id from another proceeding answers 404, exactly like a missing one.
Source links are re-checked against documents.scope on every read, so a
revoked grant hides the linked label and quote immediately.

Derived restrictions (drafts.policy) are applied on every read:
- a draft whose sources are not all permitted here (and has no recorded
  DerivedUseApproval) is listed with a banner, its quoted passages are masked,
  hidden labels never appear, it is read-only, and its bytes are not served;
- downloads are checked for their destination (``export_private`` by default,
  ``export_shared`` on request) and refused when not permitted.
"""

import re

from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.files import blob_response

from . import pdf_export, policy, services, wordfile
from .models import DerivedUseApproval, NoteBlockLink, RevisionRendition, WorkingDocument, WorkingRevision

KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DOCX = WorkingDocument.Format.DOCX
MARKDOWN = WorkingDocument.Format.MARKDOWN
DOWNLOAD_DESTINATIONS = (policy.EXPORT_PRIVATE, policy.EXPORT_SHARED)


def draft_url(code: str, draft_id: int) -> str:
    return f"/c/{code}/drafts/{draft_id}"


def revision_summary(rev: WorkingRevision, head_id: int | None, title: str | None = None) -> dict:
    frozen = next(iter(rev.renditions.all()), None) if hasattr(rev, "renditions") else None
    return {
        "number": rev.number,
        "parent": rev.parent.number if rev.parent_id else None,
        "title": rev.title if title is None else title,
        "created_at": rev.created_at,
        "created_by": rev.created_by.get_username() if rev.created_by_id else None,
        "size": rev.blob.size,
        "sha256": rev.blob.sha256,
        "media_type": rev.blob.media_type,
        "is_head": rev.id == head_id,
        "conflict_of": rev.conflict_of.number if rev.conflict_of_id else None,
        "frozen_pdf": {
            "sha256": frozen.blob.sha256, "page_count": frozen.page_count, "created_at": frozen.created_at,
            "converter": frozen.converter, "source_sha256": frozen.source_sha256,
        } if frozen else None,
    }


def _revisions(doc: WorkingDocument):
    return doc.revisions.select_related("blob", "parent", "conflict_of", "created_by", "document").prefetch_related(
        "renditions__blob"
    )


def _links(rev: WorkingRevision):
    return rev.links.select_related("version__evidence_item").order_by("position")


def _safe_title(text: str, decision: policy.DerivedDecision) -> str:
    return policy.mask_names(text, decision)


def document_payload(
    doc: WorkingDocument, rev: WorkingRevision, visible: services.VisibilityCache, ev: policy.Evaluator,
) -> dict:
    code = doc.proceeding.code
    head_number = doc.head.number if doc.head_id else None
    decision = ev.evaluate(rev, policy.UI)
    # Saves that arrived with a stale parent: kept as branches the user can reopen or copy.
    conflicts = [
        revision_summary(r, doc.head_id, _safe_title(r.title, decision))
        for r in _revisions(doc).filter(conflict_of__isnull=False).order_by("-number")[:10]
    ]
    content = rev.text if decision.allowed else policy.mask_text(rev.text, rev, decision)
    uses = {d: ev.evaluate(rev, d).summary() for d in policy.DESTINATIONS if d != policy.UI}
    payload = {
        "id": doc.id,
        "proceeding": code,
        "title": _safe_title(doc.title, decision),
        "kind": doc.kind,
        "format": doc.format,
        "origin": doc.origin,
        "privacy": doc.privacy,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
        "archived_at": doc.archived_at,
        "url": draft_url(code, doc.id),
        "head_revision": head_number,
        "revision": revision_summary(rev, doc.head_id, _safe_title(rev.title, decision)),
        "content": content,
        "masked": content != rev.text,
        "read_only": not decision.allowed,
        "restriction": decision.summary(),
        "uses": uses,
        "links": [services.link_payload(l, rev.text, code, visible) for l in _links(rev)],
        "conflicts": conflicts,
        "derived_from": _derived_from(doc, decision),
        "derivation": doc.derivation,
    }
    if doc.format == DOCX and decision.allowed:
        try:
            payload["review"] = wordfile.structure(rev.blob.path.read_bytes())
        except Exception:  # noqa: BLE001 - a summary must never break opening the draft
            payload["review"] = None
        payload["file_url"] = f"/api/proceedings/{code}/drafts/{doc.id}/revisions/{rev.number}/file"
    return payload


def _derived_from(doc: WorkingDocument, decision: policy.DerivedDecision) -> dict | None:
    if not doc.derived_from_id:
        return None
    src = doc.derived_from
    return {
        "document": src.document_id,
        "revision": src.number,
        "title": _safe_title(src.document.title, decision),
        "url": draft_url(doc.proceeding.code, src.document_id),
    }


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _document(proceeding: Proceeding, draft_id: int) -> WorkingDocument:
    return get_object_or_404(
        WorkingDocument.objects.select_related("proceeding", "head", "derived_from__document"),
        proceeding=proceeding, pk=draft_id,
    )


def _revision(doc: WorkingDocument, number: int) -> WorkingRevision:
    return get_object_or_404(_revisions(doc), number=number)


def _ctx(request: Request, proceeding: Proceeding):
    return services.VisibilityCache(proceeding), policy.Evaluator(request.user, proceeding)


def _blocked(decision: policy.DerivedDecision, what: str) -> Response:
    return Response(
        {
            "detail": (
                f"This draft draws on {_names(decision)} that is not permitted for "
                f"{policy.DESTINATION_LABELS.get(decision.destination, decision.destination)} here, so {what}."
            ),
            "restriction": decision.summary(),
        },
        status=403,
    )


def _names(decision: policy.DerivedDecision) -> str:
    names = [b["display"] for b in decision.summary()["blocked_sources"]]
    return ", ".join(names) if names else policy.HIDDEN_SOURCE


# ------------------------------------------------------------------ list / create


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


def _read_upload(upload) -> bytes | Response:
    if upload.size > wordfile.MAX_DOCX_BYTES:
        return Response({"detail": f"The Word file is larger than {wordfile.MAX_DOCX_BYTES // (1024 * 1024)} MB"},
                        status=413)
    raw = upload.read()
    try:
        wordfile.validate(raw)
    except wordfile.InvalidDocx as exc:
        return Response({"detail": str(exc)}, status=400)
    return raw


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

    built = services.build_markdown(title, sections, include_headings=data["include_headings"])
    doc = services.create_document(
        proceeding=proceeding, user=request.user, title=title, content=built.content,
        origin=WorkingDocument.Origin.FROM_SOURCE, links=built.links,
    )
    return Response(document_payload(doc, doc.head, visible, ev), status=201)


# ------------------------------------------------------------------ one draft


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


@api_view(["GET"])
def revisions(request: Request, code: str, draft_id: int) -> Response:
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    ev = policy.Evaluator(request.user, proceeding)
    decision = ev.evaluate(doc.head, policy.UI)
    return Response([
        revision_summary(r, doc.head_id, _safe_title(r.title, decision)) for r in _revisions(doc).order_by("-number")
    ])


@api_view(["GET"])
def revision_detail(request: Request, code: str, draft_id: int, number: int) -> Response:
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    return Response(document_payload(doc, _revision(doc, number), *_ctx(request, proceeding)))


def _filename(doc: WorkingDocument, rev: WorkingRevision, ext: str) -> str:
    safe = re.sub(r"[^\w\- ]+", "", doc.title, flags=re.UNICODE).strip()[:80] or f"note-{doc.id}"
    return f"{safe} (rev {rev.number}).{ext}"


def _ext(doc: WorkingDocument) -> str:
    return "docx" if doc.format == DOCX else "md"


@api_view(["GET"])
def revision_download(request: Request, code: str, draft_id: int, number: int):
    """The exact bytes saved for that revision, for a private copy or (?destination=export_shared) sharing."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    destination = request.query_params.get("destination") or policy.EXPORT_PRIVATE
    if destination not in DOWNLOAD_DESTINATIONS:
        return Response({"detail": "destination must be export_private or export_shared"}, status=400)
    decision = policy.evaluate(request.user, proceeding, rev, destination)
    if not decision.allowed:
        return _blocked(decision, "it cannot be downloaded for that purpose")
    return blob_response(request, rev.blob, _filename(doc, rev, _ext(doc)), inline=False)


@api_view(["GET"])
def revision_file(request: Request, code: str, draft_id: int, number: int):
    """The exact bytes for the in-app editor (destination ui)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    decision = policy.evaluate(request.user, proceeding, rev, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "its file is withheld")
    resp = blob_response(request, rev.blob, _filename(doc, rev, _ext(doc)), inline=False)
    resp["ETag"] = f'"{rev.blob.sha256}"'
    return resp


class CopyForm(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)


@api_view(["POST"])
def revision_copy(request: Request, code: str, draft_id: int, number: int) -> Response:
    """Start a separate note from any revision (e.g. 'keep mine as a copy' after a conflict)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(rev, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "it cannot be copied")
    form = CopyForm(data=request.data)
    form.is_valid(raise_exception=True)
    title = (form.validated_data.get("title") or "").strip() or f"{doc.title} (copy of rev {rev.number})"
    copy = services.create_document(
        proceeding=proceeding, user=request.user, title=title[:300], content=rev.text,
        origin=WorkingDocument.Origin.COPY, copy_links_from=rev, document_format=doc.format,
        data=rev.blob.path.read_bytes() if doc.format == DOCX else None, derived_from=rev,
        derivation={"copied_from": doc.id, "source_revision": rev.number},
    )
    return Response(document_payload(copy, copy.head, visible, ev), status=201)


@api_view(["POST"])
def revision_convert(request: Request, code: str, draft_id: int, number: int) -> Response:
    """A Word copy of a Markdown note revision (links travel; the note stays Markdown)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    if doc.format != MARKDOWN:
        return Response({"detail": "Only a Markdown note can be converted to Word."}, status=400)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(rev, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "it cannot be converted")
    form = CopyForm(data=request.data)
    form.is_valid(raise_exception=True)
    copy = services.convert_to_docx(revision=rev, user=request.user, title=form.validated_data.get("title"))
    return Response(document_payload(copy, copy.head, visible, ev), status=201)


class CleanCopyForm(serializers.Serializer):
    comments = serializers.ChoiceField(["keep", "remove"])
    accept_all_changes = serializers.BooleanField()
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)


@api_view(["POST"])
def revision_clean_copy(request: Request, code: str, draft_id: int, number: int) -> Response:
    """A new derivative with all tracked changes accepted. Requires the explicit choice; never a default."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    if doc.format != DOCX:
        return Response({"detail": "A clean copy is only made from a Word draft."}, status=400)
    form = CleanCopyForm(data=request.data)
    form.is_valid(raise_exception=True)
    if not form.validated_data["accept_all_changes"]:
        return Response({"detail": "Confirm that every tracked change should be accepted in the copy."}, status=400)
    visible, ev = _ctx(request, proceeding)
    decision = ev.evaluate(rev, policy.UI)
    if not decision.allowed:
        return _blocked(decision, "no clean copy can be made")
    try:
        copy = services.clean_copy(
            revision=rev, user=request.user, remove_comments=form.validated_data["comments"] == "remove",
            title=form.validated_data.get("title"),
        )
    except wordfile.InvalidDocx as exc:
        return Response({"detail": f"The clean copy could not be produced: {exc}"}, status=422)
    return Response(document_payload(copy, copy.head, visible, ev), status=201)


@api_view(["GET", "POST"])
def revision_pdf(request: Request, code: str, draft_id: int, number: int):
    """POST freezes the exact saved revision to PDF (LibreOffice); GET downloads that frozen PDF."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    rev = _revision(doc, number)
    if doc.format != DOCX:
        return Response({"detail": "Only a Word draft can be frozen to PDF."}, status=400)
    if request.method == "POST":
        decision = policy.evaluate(request.user, proceeding, rev, policy.UI)
        if not decision.allowed:
            return _blocked(decision, "it cannot be frozen")
        try:
            rendition, created = services.freeze_pdf(revision=rev, user=request.user)
        except wordfile.ConversionFailed as exc:
            return Response({"detail": f"{exc}. The saved revision is unchanged."}, status=502)
        return Response(revision_summary(_revision(doc, number), doc.head_id) | {"created": created},
                        status=201 if created else 200)
    destination = request.query_params.get("destination") or policy.EXPORT_PRIVATE
    if destination not in DOWNLOAD_DESTINATIONS:
        return Response({"detail": "destination must be export_private or export_shared"}, status=400)
    decision = policy.evaluate(request.user, proceeding, rev, destination)
    if not decision.allowed:
        return _blocked(decision, "its PDF cannot be downloaded for that purpose")
    rendition = rev.renditions.filter(kind=RevisionRendition.Kind.PDF).select_related("blob").first()
    if rendition is None:
        return Response({"detail": "This revision has not been frozen to PDF."}, status=404)
    return blob_response(request, rendition.blob, _filename(doc, rev, "pdf"), inline=False)


# ------------------------------------------------------------------ derived-use approvals


class ApprovalForm(serializers.Serializer):
    destination = serializers.ChoiceField(list(policy.DESTINATIONS))
    reason = serializers.CharField(max_length=2000)
    action = serializers.ChoiceField(DerivedUseApproval.Action.choices, default=DerivedUseApproval.Action.APPROVE)


@api_view(["GET", "POST"])
def approvals(request: Request, code: str, draft_id: int) -> Response:
    """Recorded decisions that let this draft be used despite a denied source (append-only)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    if request.method == "POST":
        form = ApprovalForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if not data["reason"].strip():
            return Response({"detail": "Record why this use is permitted."}, status=400)
        decision = policy.evaluate(request.user, proceeding, doc.head, data["destination"])
        if data["action"] == DerivedUseApproval.Action.APPROVE:
            if decision.sources_allowed:
                return Response({"detail": "Every source is already permitted; nothing to approve."}, status=400)
            if not decision.waivable:
                return Response(
                    {"detail": "A sealed source cannot be waived for a derived document."}, status=409,
                )
            waived = sorted(s.version.id for s in decision.blocked)
        else:
            waived = []
        DerivedUseApproval.objects.create(
            document=doc, revision=doc.head, proceeding=proceeding, destination=data["destination"],
            action=data["action"], waived_versions=waived, reason=data["reason"].strip(),
            approved_by=request.user,
        )
        return Response(
            policy.evaluate(request.user, proceeding, doc.head, data["destination"]).summary(), status=201,
        )
    rows = DerivedUseApproval.objects.filter(document=doc, proceeding=proceeding).select_related(
        "revision", "approved_by"
    )
    return Response([
        {
            "id": a.id, "destination": a.destination, "action": a.action, "reason": a.reason,
            "revision": a.revision.number, "at": a.at,
            "by": a.approved_by.get_username() if a.approved_by_id else None,
        }
        for a in rows
    ])


# ------------------------------------------------------------------ block links & backlinks


class BlockLinkForm(serializers.Serializer):
    block_excerpt = serializers.CharField(max_length=300, allow_blank=False)
    target_kind = serializers.ChoiceField(NoteBlockLink.TargetKind.choices)
    target_ref = serializers.CharField(max_length=120, allow_blank=False)
    target_label = serializers.CharField(max_length=250, allow_blank=False)
    target_url = serializers.CharField(max_length=300, allow_blank=False)


def _block_link_payload(link: NoteBlockLink, *, doc_title: str | None = None, excerpt: str | None = None) -> dict:
    code = link.document.proceeding.code
    return {
        "id": link.id,
        "document_id": link.document_id,
        "document_title": doc_title if doc_title is not None else link.document.title,
        "document_url": draft_url(code, link.document_id),
        "block_excerpt": excerpt if excerpt is not None else link.block_excerpt,
        "target_kind": link.target_kind,
        "target_ref": link.target_ref,
        "target_label": link.target_label,
        "target_url": link.target_url,
        "created_by": link.created_by.get_username() if link.created_by_id else None,
        "created_at": link.created_at,
    }


@api_view(["GET", "POST"])
def block_links(request: Request, code: str, draft_id: int) -> Response:
    """List or create block-level links from a note/draft to a case item in the same proceeding."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    ev = policy.Evaluator(request.user, proceeding)
    decision = ev.evaluate(doc.head, policy.UI) if doc.head_id else None

    if request.method == "POST":
        if decision is not None and not decision.allowed:
            return _blocked(decision, "block links cannot be added while the note is read-only")
        form = BlockLinkForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        link = NoteBlockLink.objects.create(
            document=doc,
            block_excerpt=data["block_excerpt"].strip()[:300],
            target_kind=data["target_kind"],
            target_ref=data["target_ref"].strip()[:120],
            target_label=data["target_label"].strip()[:250],
            target_url=data["target_url"].strip()[:300],
            created_by=request.user,
        )
        link.document = doc
        return Response(_block_link_payload(link), status=201)

    rows = doc.block_links.select_related("created_by", "document__proceeding")
    safe_title = _safe_title(doc.title, decision) if decision else doc.title
    restricted = decision is not None and not decision.allowed
    return Response([
        _block_link_payload(
            link,
            doc_title=safe_title,
            excerpt="[excerpt withheld]" if restricted else link.block_excerpt,
        )
        for link in rows
    ])


@api_view(["DELETE"])
def block_link_detail(request: Request, code: str, draft_id: int, link_id: int) -> Response:
    """Delete a block link belonging to this note/draft."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    ev = policy.Evaluator(request.user, proceeding)
    if doc.head_id:
        decision = ev.evaluate(doc.head, policy.UI)
        if not decision.allowed:
            return _blocked(decision, "block links cannot be removed while the note is read-only")
    link = get_object_or_404(NoteBlockLink, document=doc, pk=link_id)
    link.delete()
    return Response(status=204)


@api_view(["GET"])
def backlinks(request: Request, code: str) -> Response:
    """Lookup note blocks in this proceeding linked to a given target_kind and/or target_ref."""
    proceeding = _proceeding(code)
    qs = NoteBlockLink.objects.filter(document__proceeding=proceeding).select_related(
        "document__proceeding", "document__head", "created_by",
    )
    target_kind = (request.query_params.get("target_kind") or "").strip()
    target_ref = (request.query_params.get("target_ref") or "").strip()
    if target_kind:
        qs = qs.filter(target_kind=target_kind)
    if target_ref:
        qs = qs.filter(target_ref=target_ref)

    ev = policy.Evaluator(request.user, proceeding)
    out = []
    for link in qs:
        doc = link.document
        decision = ev.evaluate(doc.head, policy.UI) if doc.head_id else None
        restricted = decision is not None and not decision.allowed
        out.append(_block_link_payload(
            link,
            doc_title=_safe_title(doc.title, decision) if decision else doc.title,
            excerpt="[excerpt withheld]" if restricted else link.block_excerpt,
        ))
    return Response(out)


# ------------------------------------------------------------------ offline PDF export


@api_view(["GET"])
def export_pdf(request: Request, code: str, draft_id: int):
    """Export the current revision of a note or draft as an offline PDF."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    head = _revision(doc, doc.head.number)
    destination = request.query_params.get("destination") or policy.EXPORT_PRIVATE
    if destination not in DOWNLOAD_DESTINATIONS:
        return Response({"detail": "destination must be export_private or export_shared"}, status=400)
    visible, ev = _ctx(request, proceeding)
    ui_decision = ev.evaluate(head, policy.UI)
    if not ui_decision.allowed:
        return _blocked(ui_decision, "it cannot be exported to PDF")
    dest_decision = ev.evaluate(head, destination)
    if not dest_decision.allowed:
        return _blocked(dest_decision, "its PDF cannot be exported for that purpose")

    src_links = [services.link_payload(l, head.text, code, visible) for l in _links(head)]
    b_links = [
        {
            "target_kind": bl.target_kind,
            "target_ref": bl.target_ref,
            "target_label": bl.target_label,
        }
        for bl in doc.block_links.all()
    ]
    pdf_bytes = pdf_export.export_draft_pdf(
        doc,
        head,
        title=_safe_title(doc.title, dest_decision),
        source_links=src_links,
        block_links=b_links,
    )
    filename = pdf_export.export_filename(doc, head)
    audit.record(request.user, actions.EXPORT_DRAFT_PDF, target=("draft", doc.id, doc.title), proceeding=proceeding,
                 detail={"revision": head.number, "destination": destination, "filename": filename})
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp

