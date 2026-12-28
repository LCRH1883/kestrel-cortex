"""Reader API for non-PDF sources. Every read is scoped to the proceeding in the URL.

GET .../versions/<n>/reader   what a viewer needs: kind, processing state, the
                              displayed rendition, section blocks, Markdown
                              source, HTML preview facts, image size.
                              ?sample=1 returns a bounded read-only excerpt.
GET .../versions/<n>/preview  the sanitized HTML preview made by the worker,
                              with a CSP that blocks every network load; shown
                              in <iframe sandbox="">.
"""

from django.core import signing
from django.db import transaction
from django.db.models.functions import Substr
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.reading import SECTION_READERS, is_spreadsheet, reader_kind
from caseorg_core.documents.vault import sha256_of
from caseorg_core.review import policy

from . import markdown, sheets, workbook_review
from .html import PREVIEW_CSP
from .models import ExtractionRun, Rendition, SourceBlock
from .reading_pin import cited_reading, pinned_reading

Kind = DocumentVersion.Kind
READABLE = {ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW}
MAX_SOURCE_BYTES = 2 * 1024 * 1024
KIND_HELP = {
    "ods": "OpenDocument spreadsheet",
    "odt": "OpenDocument text",
    "rtf": "Rich Text",
    Kind.PDF: "PDF",
    Kind.DOCX: "Fixed PDF rendering of the Word file",
    Kind.HTML: "Sanitized preview of the HTML file",
    Kind.MARKDOWN: "Markdown source and rendered preview",
    Kind.IMAGE: "Captured image with OCR text",
    Kind.AUDIO: "Audio recording with a player and transcript",
    Kind.VIDEO: "Video recording with a player and transcript",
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


def _grid_details(geometry):
    """Expose only sparse display hints for visible cells. A cached value is never a citable range."""
    grid = {"cells": geometry.get("cells", [])}
    notes = {}
    for column, cell in geometry.get("attributes", {}).items():
        note = {}
        if "cached" in cell:
            cached = cell["cached"]
            note["cache_state"] = cell.get("cache_state") or ("unverified" if cached else "missing")
            note["cached"] = cached[:128] + ("…" if len(cached) > 128 else "")
        if cell.get("type") == "e":
            note["error"] = True
        if cell.get("merged"):
            note["merged"] = cell["merged"]
        if cell.get("hidden"):
            note["hidden"] = True
        if note:
            notes[column] = note
    if notes:
        grid["cell_notes"] = notes
    return grid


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
        **(_grid_details(b.geometry) if b.block_type == "sheet_row" else {}),
    }


def _allowed(user, proceeding, version):
    if not policy.decide(user, proceeding, version=version, destination=policy.UI).allowed:
        raise Http404


def _reader_sample(shown, latest, kind):
    """Use only published reading blocks. Never load the original or build the full reader model."""
    limit = 12
    sample = []
    truncated = False
    if shown:
        blocks = shown.blocks.filter(page__isnull=True).order_by("order")
        if kind in (Kind.CSV, Kind.XLSX, "ods"):
            # Extraction records Unicode code point offsets, even for quoted tabs and newlines.
            for block in blocks.only("geometry", "text", "heading_path")[:limit + 1]:
                cells = block.geometry.get("cells", [])
                values = [block.text[start:end] for start, end in cells[:8]]
                truncated |= len(cells) > 8 or any(len(value) > 128 for value in values)
                sample.append({
                    "row": " · ".join(block.heading_path)[:100],
                    "cells": [value[:128] + "…" if len(value) > 128 else value for value in values],
                })
        else:
            for row in blocks.values("block_type", excerpt=Substr("text", 1, 1025))[:limit + 1]:
                text = row["excerpt"]
                truncated |= len(text) > 1024
                sample.append({"type": row["block_type"], "text": text[:1024] + "…" if len(text) > 1024 else text})
    return Response({
        "sample": sample[:limit],
        "truncated": truncated or len(sample) > limit,
        "earlier": shown is not None and shown != latest,
    }, headers={"Cache-Control": "private, no-store"})


def _readable_run(version):
    shown = (
        ExtractionRun.readings().filter(version=version, status__in=READABLE)
        .select_related("rendition__blob")
        .order_by("-generation")
        .first()
    )
    # Use the same grid for the reader, citation target and workbook settings after a failed re-read.
    if is_spreadsheet(version) and shown and shown.status != ExtractionRun.Status.READY:
        return version.extraction_runs.filter(status=ExtractionRun.Status.READY).order_by("-generation").first() or shown
    return shown


@never_cache
@api_view(["GET"])
def reader(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _allowed(request.user, proceeding, version)
    latest = version.extraction_runs.order_by("-generation").first()
    shown = _readable_run(version)
    pinned = False
    if "reading" in request.query_params:
        shown = pinned_reading(request, proceeding, version)
        pinned = True
    display = reader_kind(version)
    fixed_or_text = version.kind in (Kind.DOCX, Kind.EMAIL, Kind.HTML, Kind.MARKDOWN)
    if "anchor" in request.query_params and (fixed_or_text or is_spreadsheet(version) or display in SECTION_READERS):
        cited = cited_reading(request, proceeding, version)
        pinned = shown != cited
        shown = cited
    elif "row" in request.query_params and is_spreadsheet(version):
        identifier = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
        row = get_object_or_404(SourceBlock, pk=identifier.run_validation(request.query_params["row"]),
                                run__version=version, block_type="sheet_row")
        if not shown or row.run_id != shown.pk:
            shown = get_object_or_404(version.extraction_runs, pk=row.run_id, status__in=READABLE)
            pinned = True
    if request.query_params.get("sample") == "1":
        return _reader_sample(shown, latest, display)
    body: dict = {
        "historical": pinned,
        "label": version.evidence_item.label,
        "version": version.number,
        "kind": version.kind,
        "reader_kind": display,
        "kind_help": KIND_HELP.get(display, version.get_kind_display()),
        "original_name": version.original_name,
        "media_type": version.blob.media_type,
        "sha256": version.blob.sha256,
        "latest_run": _run_summary(latest),
        "run": None,
        "rendition": None,
        "blocks": [],
        "citable": bool(not pinned and shown and shown.status == ExtractionRun.Status.READY),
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
        if version.kind == Kind.XLSX:
            body["run"]["workbook_counts"] = workbook_review.counts(shown)
        body["rendition"] = _rendition(shown.rendition)
        body["blocks"] = [block_payload(b) for b in shown.blocks.filter(page__isnull=True).order_by("order")]
        if version.kind == Kind.EMAIL and not shown.rendition_id:
            body["citable"] = False  # Mail sections have no stable citation key. Cite only a fixed page.

    if version.kind == Kind.MARKDOWN:
        raw = version.blob.path.read_bytes()[: MAX_SOURCE_BYTES + 1]
        text, facts = markdown.source_text(raw[:MAX_SOURCE_BYTES])
        body["source"] = {"text": text, "truncated": len(raw) > MAX_SOURCE_BYTES, **facts}
    if version.kind == Kind.HTML:
        preview = _preview_rendition(version, shown)
        suffix = ""
        if "anchor" in request.query_params:
            ident = serializers.IntegerField().run_validation(request.query_params["anchor"])
            suffix = f"?anchor={ident}"
        body["preview"] = {
            "available": preview is not None,
            "url": f"/api/proceedings/{code}/evidence/{label}/versions/{number}/preview{suffix}" if preview else None,
            "omitted": (preview.options or {}).get("omitted", {}) if preview else {},
            "csp": PREVIEW_CSP,
        }
    if version.kind == Kind.IMAGE and shown is not None:
        body["image"] = (shown.details or {}).get("image")
    return Response(body)


def _preview_rendition(version: DocumentVersion, shown: ExtractionRun | None) -> Rendition | None:
    if shown is None:
        return None
    return (
        Rendition.objects.filter(source_version=version, kind=Rendition.Kind.SAFE_HTML, produced_by=shown)
        .select_related("blob")
        .order_by("-produced_by__generation")
        .first()
    )


@api_view(["GET"])
@xframe_options_sameorigin
def preview(request: Request, code: str, label: str, number: int) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _allowed(request.user, proceeding, version)
    if version.kind != Kind.HTML:
        raise Http404("No preview for this version")
    shown = cited_reading(request, proceeding, version) if "anchor" in request.query_params else _readable_run(version)
    rendition = _preview_rendition(version, shown)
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
    _allowed(request.user, proceeding, version)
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


@api_view(["POST"])
def csv_reading(request: Request, code: str, label: str, number: int) -> Response:
    return _spreadsheet_reading(request, code, label, number, Kind.CSV)


@api_view(["POST"])
def workbook_reading(request: Request, code: str, label: str, number: int) -> Response:
    return _spreadsheet_reading(request, code, label, number, Kind.XLSX)


def _spreadsheet_reading(request, code, label, number, kind):
    """Bind a short-lived preview to the user, proceeding, bytes, generation and exact options."""
    from .jobs import queue_extraction

    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _allowed(request.user, proceeding, version)
    if version.kind != kind:
        raise Http404
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"detail": "Choose spreadsheet settings."})
    token = request.data.get("preview")
    workbook = kind == Kind.XLSX
    salt = "extraction.workbook_preview" if workbook else "extraction.csv_preview"
    try:
        options = (workbook_review.selection(request.data) if workbook
                   else sheets.csv_options(request.data.get("options")))
        blob = version.blob
        if sha256_of(blob.path) != blob.sha256:
            return Response({"detail": "Source integrity check failed."}, status=409)
        if token is None and not workbook:
            sample = sheets.csv_preview(blob.path, options)
    except ValueError as exc:
        raise serializers.ValidationError({"detail": str(exc)}) from exc
    except OSError:
        return Response({"detail": "Reconnect the source drive and try again."}, status=409)
    with transaction.atomic():
        version = DocumentVersion.objects.select_for_update().get(pk=version.pk)
        _allowed(request.user, proceeding, version)
        if version.blob_id != blob.pk or version.kind != kind:
            return Response({"detail": "Source changed. Review the settings again."}, status=409)
        latest = version.extraction_runs.order_by("-generation").first()
        if latest and latest.status in ("pending", "running"):
            return Response({"detail": "Wait for the current reading to finish."}, status=409)
        identity = [request.user.pk, proceeding.pk, version.pk, blob.sha256, latest.pk if latest else None, options]
        if workbook:
            previous = _readable_run(version)
            if not previous or "hidden_sheets" not in previous.details:
                return Response({"detail": "Read the workbook before choosing hidden content."}, status=409)
            counts = workbook_review.counts(previous)
            if options and counts is None:
                return Response({"detail": "Refresh the counts with a visible-only reading first."}, status=409)
            if counts and any(not counts[group] for group in options):
                return Response({"detail": "Check the hidden content in the latest workbook reading."}, status=409)
            sample = {"counts": counts, "include": options}
            identity.extend([previous.pk, counts])
        if token is None:
            sample["preview"] = signing.dumps(identity, salt=salt)
            return Response(sample, headers={"Cache-Control": "private, no-store"})
        try:
            if (not isinstance(token, str) or len(token) > 1024 or
                    signing.loads(token, salt=salt, max_age=900) != identity):
                raise signing.BadSignature
        except signing.BadSignature:
            return Response({"detail": "Preview these settings again before applying them."}, status=409)
        if workbook:
            run = workbook_review.queue(request.user, proceeding, version, options)
        else:
            run = queue_extraction(version, csv_options=options)
            logged = audit.record(
                request.user, actions.CSV_SETTINGS_APPLIED, target=version, proceeding=proceeding,
                detail={"generation": run.generation, "encoding": options["encoding"],
                        "delimiter": options["delimiter"], "quoting": options.get("quoting", "double")},
            )
            if logged is None:
                raise serializers.ValidationError({"detail": "Could not record the CSV settings. No reading was queued."})
    return Response({"generation": run.generation}, status=202)
