"""Saved revisions: list, open, download, copy, convert to Word, clean copy and frozen PDF."""

import re

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents import outside_links
from caseorg_core.documents.files import blob_response

from . import policy, services, wordfile
from .api_shared import (
    DOCX, DOWNLOAD_DESTINATIONS, MARKDOWN, _blocked, _ctx, _document, _proceeding, _revision, _revisions,
    _safe_title, document_payload, revision_summary,
)
from .models import RevisionRendition, WorkingDocument, WorkingRevision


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
        linked = outside_links.linked_pictures(rev.blob.path.read_bytes())
        return Response(revision_summary(_revision(doc, number), doc.head_id)
                        | {"created": created, "linked_pictures": linked},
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
