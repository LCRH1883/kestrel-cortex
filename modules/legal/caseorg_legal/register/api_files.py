"""Endpoints for a court document's names, drafts, version files, and deleting or moving a version.

Each change answers with the document's full detail, like the other register endpoints."""

from __future__ import annotations

from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import doc_files, names, services
from .models import DocumentFamily


def _run(proceeding, family_id: int, fn, status: int = 200) -> Response:
    try:
        fn()
    except (doc_files.FileError, ValueError) as exc:
        return Response({"detail": str(exc)}, status=400)
    except ProtectedError:
        return Response({"detail": "Something else in the case still points at this, so it was left as it is."},
                        status=409)
    return Response(services.get_family_detail(proceeding, family_id), status=status)


def _reason(request: Request) -> str:
    return str(request.data.get("reason") or "")


@api_view(["PATCH"])
def document_names(request: Request, code: str, family_id: int) -> Response:
    """Rename: {display_label?, short_name?, other_names?: [..], keep_old_name?: bool}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    family = get_object_or_404(DocumentFamily, proceeding=proceeding, id=family_id)
    return _run(proceeding, family_id, lambda: names.rename(family, request.data))


@api_view(["POST"])
def drafts(request: Request, code: str, family_id: int) -> Response:
    """Keep a draft: {evidence_label, title?, beside_version_id?, note?}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    return _run(proceeding, family_id,
                lambda: doc_files.add_draft(proceeding, family_id, request.data, request.user), status=201)


@api_view(["PATCH", "DELETE"])
def draft_detail(request: Request, code: str, family_id: int, draft_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "DELETE":
        return _run(proceeding, family_id, lambda: doc_files.delete_draft(
            proceeding, family_id, draft_id, _reason(request), request.user))
    return _run(proceeding, family_id, lambda: doc_files.update_draft(proceeding, family_id, draft_id, request.data))


@api_view(["POST"])
def draft_make_version(request: Request, code: str, family_id: int, draft_id: int) -> Response:
    """Make the draft a version: the add-version fields, plus keep_draft (default true)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    return _run(proceeding, family_id, lambda: doc_files.make_version(
        proceeding, family_id, draft_id, request.data, request.user), status=201)


@api_view(["POST"])
def version_files(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """Add a file to a version: {evidence_label, kind, note?}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    return _run(proceeding, family_id, lambda: doc_files.add_version_file(
        proceeding, family_id, version_id, request.data, request.user), status=201)


@api_view(["DELETE"])
def version_file_detail(request: Request, code: str, family_id: int, version_id: int, file_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return _run(proceeding, family_id, lambda: doc_files.delete_version_file(
        proceeding, family_id, version_id, file_id, _reason(request), request.user))


@api_view(["GET", "POST"])
def version_remove(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """GET: what deleting the version would remove, or why it can't be. POST {reason}: delete it."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(doc_files.delete_preview(proceeding, family_id, version_id))
    try:
        family = doc_files.delete_version(proceeding, family_id, version_id, _reason(request), request.user)
    except ProtectedError:
        return Response({"detail": "Something else in the case still points at this version."}, status=409)
    if family is None:  # it was the only version: the document is gone
        return Response({"deleted_document": family_id})
    return Response(services.get_family_detail(proceeding, family_id))


@api_view(["POST"])
def document_remove(request: Request, code: str, family_id: int) -> Response:
    """Delete a court document with its versions, drafts and files (files go to the Trash)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        doc_files.delete_document(proceeding, family_id, _reason(request), request.user)
    except ProtectedError:
        return Response({"detail": "Something else in the case still points at this document."}, status=409)
    return Response({"deleted_document": family_id})


@api_view(["POST"])
def version_move(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """Move a version to another document of this case: {family_id}. Answers with the target's detail."""
    proceeding = get_object_or_404(Proceeding, code=code)
    target = request.data.get("family_id")
    if not isinstance(target, int):
        return Response({"detail": "Choose the document to move it to."}, status=400)
    return _run(proceeding, target, lambda: doc_files.move_version(
        proceeding, family_id, version_id, target, request.user))
