"""Reader API for non-PDF sources. Every read is scoped to the proceeding in the URL.

GET .../versions/<n>/reader   what a viewer needs: kind, processing state, the
                              displayed rendition, section blocks, Markdown
                              source, HTML preview facts, image size.
GET .../versions/<n>/preview  the sanitized HTML preview made by the worker,
                              with a CSP that blocks every network load; shown
                              in <iframe sandbox="">.
"""

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion

from . import markdown
from .html import PREVIEW_CSP
from .models import ExtractionRun, Rendition, SourceBlock

Kind = DocumentVersion.Kind
READABLE = {ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW}
MAX_SOURCE_BYTES = 2 * 1024 * 1024
KIND_HELP = {
    Kind.PDF: "PDF",
    Kind.DOCX: "Fixed PDF rendering of the Word file",
    Kind.HTML: "Sanitized preview of the HTML file",
    Kind.MARKDOWN: "Markdown source and rendered preview",
    Kind.IMAGE: "Captured image with OCR text",
}


def _run_summary(run):
    from caseorg_core.documents.api import run_summary

    return run_summary(run)


def _rendition(r: Rendition | None) -> dict | None:
    if r is None:
        return None
    return {
        "id": r.id,
        "kind": r.kind,
        "kind_label": r.get_kind_display(),
        "pipeline": r.pipeline_version,
        "options": r.options,
        "sha256": r.blob.sha256,
        "size": r.blob.size,
        "created_at": r.created_at,
    }


def block_payload(b) -> dict:
    return {
        "id": b.id,
        "key": b.block_key,
        "type": b.block_type,
        "text": b.text,
        "heading_path": b.heading_path,
        "line_start": b.line_start,
        "line_end": b.line_end,
        "page_hint": b.page_hint,
        "origin": b.origin,
    }


@api_view(["GET"])
def reader(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    latest = version.extraction_runs.order_by("-generation").first()
    shown = (
        version.extraction_runs.filter(status__in=READABLE)
        .select_related("rendition__blob")
        .order_by("-generation")
        .first()
    )
    body: dict = {
        "label": version.evidence_item.label,
        "version": version.number,
        "kind": version.kind,
        "kind_help": KIND_HELP.get(version.kind, version.get_kind_display()),
        "original_name": version.original_name,
        "media_type": version.blob.media_type,
        "sha256": version.blob.sha256,
        "latest_run": _run_summary(latest),
        "run": None,
        "rendition": None,
        "blocks": [],
        "citable": bool(shown and shown.status == ExtractionRun.Status.READY),
    }
    if shown is not None:
        body["run"] = {
            "id": shown.id,
            "generation": shown.generation,
            "status": shown.status,
            "profile": shown.profile,
            "page_count": shown.page_count,
            "details": shown.details,
            "tool_versions": shown.tool_versions,
        }
        body["rendition"] = _rendition(shown.rendition)
        body["blocks"] = [block_payload(b) for b in shown.blocks.filter(page__isnull=True).order_by("order")]

    if version.kind == Kind.MARKDOWN:
        raw = version.blob.path.read_bytes()[: MAX_SOURCE_BYTES + 1]
        text, facts = markdown.source_text(raw[:MAX_SOURCE_BYTES])
        body["source"] = {"text": text, "truncated": len(raw) > MAX_SOURCE_BYTES, **facts}
    if version.kind == Kind.HTML:
        preview = _preview_rendition(version)
        body["preview"] = {
            "available": preview is not None,
            "url": f"/api/proceedings/{code}/evidence/{label}/versions/{number}/preview" if preview else None,
            "omitted": (preview.options or {}).get("omitted", {}) if preview else {},
            "csp": PREVIEW_CSP,
        }
    if version.kind == Kind.IMAGE and shown is not None:
        body["image"] = (shown.details or {}).get("image")
    return Response(body)


def _preview_rendition(version: DocumentVersion) -> Rendition | None:
    return (
        Rendition.objects.filter(source_version=version, kind=Rendition.Kind.SAFE_HTML, produced_by__status__in=READABLE)
        .select_related("blob")
        .order_by("-produced_by__generation")
        .first()
    )


@api_view(["GET"])
@xframe_options_sameorigin
def preview(request: Request, code: str, label: str, number: int) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if version.kind != Kind.HTML:
        raise Http404("No preview for this version")
    rendition = _preview_rendition(version)
    if rendition is None:
        raise Http404("The preview is not ready")
    resp = HttpResponse(rendition.blob.path.read_bytes(), content_type="text/html; charset=utf-8")
    resp["Content-Security-Policy"] = PREVIEW_CSP + "; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    resp["Referrer-Policy"] = "no-referrer"
    resp["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


@api_view(["GET"])
def block_text(request: Request, code: str, block_id: int) -> Response:
    """Full stored text and locator of one readable SourceBlock, scoped to the proceeding."""
    proceeding = get_object_or_404(Proceeding, code=code)
    block = (
        SourceBlock.objects.select_related("run__version__evidence_item")
        .filter(pk=block_id, run__status__in=READABLE)
        .first()
    )
    if block is None:
        raise Http404("No such block")
    version = block.run.version
    item = version.evidence_item
    if not (
        scope.visible_items(proceeding).filter(pk=item.pk).exists()
        and scope.visible_versions(proceeding, item).filter(pk=version.pk).exists()
    ):
        raise Http404("No such block")
    return Response({
        **block_payload(block),
        "label": item.label,
        "version": version.number,
        "page": block.page,
    })
