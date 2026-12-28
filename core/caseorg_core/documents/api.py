"""Evidence API: import, list, detail, file bytes, extracted text and retry.

All reads resolve through documents.scope for the proceeding in the URL.
"""

import re

from django.db import transaction
from django.db.models import Count, Prefetch, Window
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import carry
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun, Rendition
from caseorg_core.extraction.reading_pin import cited_reading, pinned_reading
from caseorg_core.sync.labels import NoLabelBlock

from caseorg_core import audit
from caseorg_core.audit import actions

from . import api_links, details, filing_history, item_flags, numbering, placeholders, placement, scope, transfer, volumes
from .detect import UnsupportedFile
from .files import blob_response
from .intake import CORRESPONDENCE, MAIL_AREAS, DuplicateEvidence, ImportMeta, duplicates_in_case, import_file
from .models import Acquisition, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange
from .reading import reader_kind
from .vault import UploadTooLarge

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
INBOX_CODES = {"", "inbox"}


class ImportForm(serializers.Serializer):
    file = serializers.FileField()
    # Blank or "inbox": the file waits in the Evidence Inbox, visible in no proceeding.
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=30)
    request_id = serializers.RegexField(REQUEST_ID_RE)
    check_duplicate = serializers.BooleanField(required=False, default=False)
    title = serializers.CharField(required=False, allow_blank=True, max_length=300)
    method = serializers.ChoiceField(Acquisition.Method.choices, required=False)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)
    conditions = serializers.CharField(required=False, allow_blank=True)
    replace_file = serializers.BooleanField(required=False, default=False)
    attach_to = serializers.CharField(required=False, allow_blank=True, max_length=30)
    # The area of the case the file belongs in when it is not working evidence (see documents.placement).
    placed_in = serializers.RegexField(r"^[a-z][a-z0-9_]{0,29}$", required=False, allow_blank=True)
    # Client key shared by the files of one Add files drawer: they become one upload (review.ImportBatch).
    batch = serializers.RegexField(REQUEST_ID_RE, required=False)


def run_summary(run: ExtractionRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id,
        "generation": run.generation,
        "status": run.status,
        "status_label": run.get_status_display(),
        "page_count": run.page_count,
        "ocr_pages": run.ocr_pages,
        "failed_step": run.failed_step,
        "error": run.error,
        "attempts": run.attempts,
        "has_reading_copy": run.rendition_id is not None
        and run.rendition.kind in (Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF),
        "reading_copy_kind": run.rendition.kind if run.rendition_id else None,
        "can_retry": run.status in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW},
        "forced_ocr": bool((run.details or {}).get("force_ocr")),
        "finished_at": run.finished_at,
    }


def latest_run(version: DocumentVersion) -> ExtractionRun | None:
    runs = getattr(version, "prefetched_runs", None)
    if runs is not None:
        return runs[0] if runs else None
    return version.extraction_runs.order_by("-generation").first()


def version_summary(version: DocumentVersion, *, passages: dict | None) -> dict:
    return {
        "number": version.number,
        "kind": version.kind,
        "reader_kind": reader_kind(version),
        "original_name": version.original_name,
        "size": version.blob.size,
        "sha256": version.blob.sha256,
        "created_at": version.created_at,
        "storage": volumes.storage_note(version.blob),
        "extraction": run_summary(latest_run(version)),
        "passages": passages,
    }


def _versions(proceeding):
    return (
        scope.all_visible_versions(proceeding)
        .select_related("blob__volume")
        .prefetch_related(
            Prefetch(
                "extraction_runs",
                queryset=ExtractionRun.objects.select_related("rendition").order_by(
                    "version_id", "-generation"
                ).distinct("version_id"),
                to_attr="prefetched_runs",
            )
        )
        .order_by("number")
    )


@api_view(["POST"])
@parser_classes([MultiPartParser])
def imports(request: Request) -> Response:
    form = ImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    code = (data.get("proceeding") or "").strip()
    proceeding = None if code.lower() in INBOX_CODES else get_object_or_404(Proceeding, code=code)
    attach_to = None
    if data["replace_file"]:
        if proceeding is None or not data.get("attach_to"):
            return Response({"detail": "Choose a case and an item to replace."}, status=400)
        attach_to = scope.item_or_404(proceeding, data["attach_to"])
    elif data.get("attach_to"):
        if proceeding is not None:
            attach_to = (
                EvidenceItem.objects.filter(
                    proceeding=proceeding, label=data["attach_to"], trashed_at__isnull=True
                ).first()
                or scope.item_or_404(proceeding, data["attach_to"])
            )
        else:
            attach_to = get_object_or_404(
                EvidenceItem, proceeding__isnull=True, label=data["attach_to"], trashed_at__isnull=True
            )
    batch = None
    if data.get("batch"):
        from caseorg_core.review import list_views  # review builds on documents, not the reverse

        try:
            batch = list_views.upload_batch(request.user, data["batch"])
        except list_views.BatchTaken as exc:
            return Response({"detail": str(exc)}, status=409)
    upload = data["file"]
    if (upload.name.lower().endswith(".zip") and not upload.name.lower().endswith(".maildir.zip")
            and attach_to is None and not data.get("placed_in")):
        return _import_archive(request, upload, proceeding, data, batch)
    try:
        result = import_file(
            user=request.user,
            stream=upload,
            filename=upload.name,
            proceeding=proceeding,
            request_id=data["request_id"],
            check_duplicate=data["check_duplicate"],
            replace_file=data["replace_file"],
            attach_to=attach_to,
            meta=ImportMeta(
                title=data.get("title", ""),
                method=data.get("method") or Acquisition.Method.OTHER,
                received_from=data.get("received_from", ""),
                received_on=data.get("received_on"),
                conditions=data.get("conditions", ""),
            ),
            # A file saved straight into a numbered area (Court documents: CD-0001, Correspondence) is numbered there,
            # for a case or for the Inbox. With no area chosen, an email or mailbox is still correspondence, never evidence.
            area=data.get("placed_in") or "",
            area_by_kind=None if data.get("placed_in") else MAIL_AREAS,
            batch=batch,
        )
    except DuplicateEvidence as exc:
        return Response(
            {"code": "duplicate_evidence", "detail": str(exc), "duplicate_of": exc.labels},
            status=409,
        )
    except (UnsupportedFile, UploadTooLarge) as exc:
        return Response({"detail": str(exc)}, status=400)
    except NoLabelBlock as exc:
        return Response({"detail": str(exc)}, status=409)

    item = result.acquisition.evidence_item
    if result.replayed:
        # A request ID alone cannot authorise access to a previous import.
        acquisition = result.acquisition
        visible = (
            scope.visible_acquisitions(proceeding).filter(pk=acquisition.pk).exists()
            if proceeding else not acquisition.grants.exists() and item.trashed_at is None
        )
        if not visible or acquisition.created_by_id != request.user.pk or (attach_to and item != attach_to):
            return Response({"detail": "This request ID is already in use."}, status=409)

    created = not (result.replayed or result.unchanged)
    if created and attach_to is not None and proceeding is not None:
        audit.record(request.user, actions.EVIDENCE_REPLACED, target=item, proceeding=proceeding,
                     detail={"version": result.version.number})
    if created and proceeding is not None and data.get("placed_in") and item.area == data["placed_in"]:
        # (A new version of an existing item keeps that item's kind: evidence is never refiled by an upload.)
        placement.place(proceeding, item, data["placed_in"], user=request.user)
    if created and item.area == CORRESPONDENCE and result.version.kind not in MAIL_AREAS:
        from caseorg_core.correspondence.services import ingest  # correspondence builds on documents, not the reverse

        ingest.file_as_letter(item)
    return Response(
        {
            "label": item.label,
            "title": item.title,
            "area": item.area,
            "version": version_summary(result.version, passages=carry.summary(proceeding, result.version)),
            "acquisition_id": result.acquisition.id,
            "proceeding": proceeding.code if proceeding else None,
            "inbox": proceeding is None,
            "replayed": result.replayed,
            "unchanged": result.unchanged,
            "duplicate_of": result.duplicate_of,
            "duplicate_elsewhere": result.duplicate_elsewhere,
        },
        status=201 if created else 200,
    )


def _import_archive(request, upload, proceeding, data, batch=None) -> Response:
    """A .zip: every file in it through the normal intake, each keeping its folder (documents.archives)."""
    from . import archives

    try:
        result = archives.import_archive(
            user=request.user, stream=upload, filename=upload.name, proceeding=proceeding,
            request_id=data["request_id"],
            meta=ImportMeta(method=data.get("method") or Acquisition.Method.OTHER,
                            received_from=data.get("received_from", ""), received_on=data.get("received_on"),
                            conditions=data.get("conditions", "")),
            batch=batch,
        )
    except (UnsupportedFile, UploadTooLarge) as exc:
        return Response({"detail": str(exc)}, status=400)
    except NoLabelBlock as exc:
        return Response({"detail": str(exc)}, status=409)
    first = result.imported[0] if result.imported else None
    replayed = bool(result.imported) and all(row["replayed"] for row in result.imported)
    return Response(
        {
            "label": first["label"] if first else "",
            "title": upload.name,
            "area": "",
            "proceeding": proceeding.code if proceeding else None,
            "inbox": proceeding is None,
            "replayed": replayed,
            "duplicate_of": [],
            "duplicate_elsewhere": False,
            "archive": result.as_json(),
        },
        status=200 if replayed else 201,
    )


@api_view(["GET"])
def evidence_list(request: Request, code: str) -> Response:
    """Evidence only (EV-). Correspondence and court documents are never evidence and have their own lists; a file
    picker that may choose any stored file (a court document's version, a draft's source) asks for ``?area=all``."""
    from caseorg_core.review import list_views  # review builds on documents, not the reverse

    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        # View tabs: ?view=court|privileged|all &reading=unreviewed|part_read &undated=1 &upload=<batch id>
        view_filters = list_views.parse(request.query_params)
    except list_views.FilterError as exc:
        return Response({"detail": str(exc)}, status=400)
    rows = []
    visible = scope.visible_items(proceeding)
    if request.query_params.get("area") != "all":
        visible = visible.filter(area=numbering.EVIDENCE_AREA)
    items = list(visible.order_by("label"))
    related = api_links.related_types(proceeding)
    source_ids = {item.copied_from_id for item in items if item.copied_from_id}
    sources = dict(scope.visible_items(proceeding).filter(pk__in=source_ids).values_list("pk", "label"))
    source_versions = set(scope.all_visible_versions(proceeding).filter(
        evidence_item_id__in=source_ids
    ).values_list("evidence_item_id", "number"))
    item_ids = [item.pk for item in items]
    versions = _versions(proceeding).filter(evidence_item_id__in=item_ids).annotate(
        visible_count=Window(Count("pk"), partition_by="evidence_item_id")
    ).order_by("evidence_item_id", "-number").distinct("evidence_item_id")
    latest_by_item = {v.evidence_item_id: v for v in versions}
    passages = carry.summaries(proceeding, latest_by_item.values())
    acquisitions = scope.visible_acquisitions(proceeding).filter(evidence_item_id__in=item_ids).order_by(
        "evidence_item_id", "created_at", "pk"
    ).distinct("evidence_item_id").only("evidence_item_id", "received_from", "received_on")
    first_by_item = {a.evidence_item_id: a for a in acquisitions}
    flags = scope.flags_for_items(proceeding, items)
    more = item_flags.extra(proceeding, items)  # badges from other apps, worked out once for the whole list
    columns = details.summaries(proceeding, items)  # document date, type, author, events, exhibit (CF3)
    no_file = placeholders.placeholder_ids(item_ids)
    uploads = list_views.uploads(proceeding, item_ids)  # the upload each item came in with (view tabs)
    from caseorg_core.correspondence.models import Correspondence as CorrModel

    placed = placement.areas(proceeding, item_ids)
    corr_in_evidence = dict(
        CorrModel.objects.filter(evidence_item_id__in=item_ids).values_list(
            "evidence_item_id", "in_evidence"
        )
    )
    for item in items:
        latest = latest_by_item.get(item.pk)
        first_acq = first_by_item.get(item.pk)
        source = sources.get(item.copied_from_id)
        if item.copied_from_version and (item.copied_from_id, item.copied_from_version) not in source_versions:
            source = None
        rows.append(
            {
                "id": item.id,
                "label": item.label,
                "title": item.title,
                "document_date": item.document_date,
                "kind": latest.kind if latest else None,
                "in_evidence": corr_in_evidence.get(item.id),
                "placed_in": placed.get(item.id, ""),
                "area": item.area,
                "copied_from": source,
                "origin": transfer.origin_summary(item),
                **api_links.link_summary(related.get(item.id, {})),
                "version": version_summary(latest, passages=passages.get(latest.pk)) if latest else None,
                "version_count": latest.visible_count if latest else 0,
                "received_from": first_acq.received_from if first_acq else "",
                "received_on": first_acq.received_on if first_acq else None,
                "created_at": item.created_at,
                # Review badges for this proceeding only (privilege, restriction, family hold).
                "flags": flags.get(item.id, []) + more.get(item.id, []),
                **columns.get(item.id, {}),
                "placeholder": item.id in no_file,
                "upload": uploads.get(item.id),
            }
        )
    rows = list_views.apply(request.user, proceeding, rows, view_filters)
    if wanted := request.query_params.get("flag"):
        # ?flag=any | none | <code>[,<code>]
        codes = set(wanted.split(","))
        if codes == {"any"}:
            rows = [r for r in rows if r["flags"]]
        elif codes == {"none"}:
            rows = [r for r in rows if not r["flags"]]
        else:
            rows = [r for r in rows if codes & {f["code"] for f in r["flags"]}]
    return Response(rows)


def _grant_summary(grant, *, hide_source: bool) -> dict:
    # Imported lazily: review depends on documents, not the other way round at import time.
    from caseorg_core.review import grants

    history = [grants.change_json(change) for change in grant.filing_changes]
    latest = history[-1] if history else None
    basis = grant.basis
    # The automatic grant and its first history entry both contain the original label.
    if hide_source and basis.startswith("Copy of "):
        basis = "Copy of an unavailable source"
        for change in history:
            if not change["from_status"] and change["reason"].startswith("Copy of "):
                change["reason"] = basis
    return {
        "id": grant.id,
        "purpose": grant.get_purpose_display(),
        "audience": grant.get_audience_display(),
        "status": grant.status,
        "basis": basis,
        "latest_change": latest,
        "history": [{k: v for k, v in row.items() if k != "reason"} for row in history],
    }


def _attachment_origins(actor, proceeding, item):
    """Show recorded or corrected relationships within the current case."""
    from caseorg_core.correspondence.models import AttachmentReceiptCorrection
    from caseorg_core.correspondence.services.family import existing_part
    from caseorg_core.review import policy

    from .models import FamilyLink

    receipts = scope.visible_acquisitions(proceeding)
    corrections = AttachmentReceiptCorrection.objects.filter(proceeding=proceeding, superseded_by__isnull=True)
    links = item.family_parents.filter(
        role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE, FamilyLink.Role.INLINE],
        child_version__evidence_item=item, child_acquisition__evidence_item=item, child_acquisition__in=receipts,
        parent_version__in=scope.all_visible_versions(proceeding),
    ).select_related("parent_version__evidence_item", "child_version", "child_acquisition")
    result = []
    for link in ([] if item.area else links):
        parent = link.parent_version
        if (link.child_acquisition.blob_id != link.child_version.blob_id
                or not policy.decide(actor, proceeding, version=link.child_version,
                                     acquisition=link.child_acquisition).allowed
                or not policy.decide(actor, proceeding, version=parent).allowed):
            continue
        corrected = corrections.filter(parent_version=parent, locator=link.locator)
        if corrected.exists():
            # A correction displaces only its own receipt. Keep another receipt's proven instance.
            other_parents = receipts.filter(evidence_item=parent.evidence_item, blob_id=parent.blob_id).exclude(
                pk__in=corrected.values("parent_acquisition_id"),
            )
            if not any(
                policy.decide(actor, proceeding, version=parent, acquisition=receipt).allowed
                and existing_part(receipt, link.locator, item, blob_id=link.child_version.blob_id)
                == link.child_acquisition
                for receipt in other_parents
            ):
                continue
        result.append({"parent": parent.evidence_item.label, "version": parent.number,
                       "child_version": link.child_version.number, "occurrence": link.occurrence})

    for correction in corrections.filter(
        parent_acquisition__in=receipts, child_acquisition__in=receipts, child_version__evidence_item=item,
    ).select_related("parent_version__evidence_item", "parent_acquisition", "child_version", "child_acquisition"):
        heads = corrections.filter(parent_acquisition_id=correction.parent_acquisition_id, locator=correction.locator)
        parent, child = correction.parent_version, correction.child_version
        if (heads.exclude(parent_version=parent, child_version=child,
                          child_acquisition_id=correction.child_acquisition_id).exists()
                or heads.order_by("pk").values_list("pk", flat=True).first() != correction.pk):
            continue
        if (not policy.decide(actor, proceeding, version=parent, acquisition=correction.parent_acquisition).allowed
                or not policy.decide(actor, proceeding, version=child, acquisition=correction.child_acquisition).allowed):
            continue
        result.append({"parent": parent.evidence_item.label, "version": parent.number,
                       "child_version": child.number, "occurrence": correction.sources.get("family_occurrence"),
                       "locator": correction.locator, "correction_id": correction.pk,
                       "parent_receipt_id": correction.parent_acquisition_id,
                       "child_receipt_id": correction.child_acquisition_id})
    return result


def _copied_from(proceeding, item) -> dict | None:
    """Where an evidence copy came from, when this case can see the original."""
    if not item.copied_from_id:
        return None
    source = scope.visible_items(proceeding).filter(pk=item.copied_from_id).first()
    if not source:
        return None
    version = item.copied_from_version
    if version and not scope.visible_versions(proceeding, source).filter(number=version).exists():
        return None
    return {"label": source.label, "version": version}


class ItemEditForm(serializers.Serializer):
    document_date = serializers.DateField(allow_null=True)


@api_view(["GET", "PATCH"])
def evidence_detail(request: Request, code: str, label: str) -> Response:
    """GET: the item in this case. PATCH {document_date: "YYYY-MM-DD" | null}: the date the document bears."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    if request.method == "PATCH":
        form = ItemEditForm(data=request.data)
        form.is_valid(raise_exception=True)
        item.document_date = form.validated_data["document_date"]
        item.save(update_fields=["document_date"])
    source = _copied_from(proceeding, item)
    versions = list(_versions(proceeding).filter(evidence_item=item))
    passages = carry.summaries(proceeding, versions)
    acquisitions = (
        scope.visible_acquisitions(proceeding).filter(evidence_item=item).select_related("created_by").prefetch_related(
            Prefetch("grants", queryset=UseGrant.objects.filter(proceeding=proceeding).prefetch_related(
                Prefetch("changes", queryset=UseGrantChange.objects.select_related("changed_by").order_by(
                    "changed_at", "pk"
                ), to_attr="filing_changes")
            ), to_attr="case_grants")
        )
    )
    return Response(
        {
            "label": item.label,
            "title": item.title,
            "document_date": item.document_date,
            "area": item.area,
            "copied_from": source,
            "origin": transfer.origin_summary(item),
            "attachment_origins": _attachment_origins(request.user, proceeding, item),
            "filing_record": filing_history.filing_record(proceeding, item),
            # Identical bytes recorded separately (e.g. imported on another device), as the import reports it.
            "duplicate_of": duplicates_in_case(request.user, proceeding, item),
            **api_links.link_summary(api_links.related_types(proceeding, item).get(item.id, {})),
            "evidence_copies": sorted(
                scope.visible_items(proceeding).filter(copied_from=item).values_list("label", flat=True)
            ),
            "old_labels": sorted(item.label_aliases.values_list("label", flat=True)),
            # A physical item held with no file: nothing to open, read or download.
            "placeholder": not versions and placeholders.is_placeholder(item),
            "flags": scope.flags_for(proceeding, item) + item_flags.extra(proceeding, [item]).get(item.id, []),
            "versions": [version_summary(v, passages=passages.get(v.pk)) for v in versions],
            "acquisitions": [
                {
                    "id": a.id,
                    "original_filename": a.original_filename,
                    "method": a.get_method_display(),
                    "received_from": a.received_from,
                    "received_on": a.received_on,
                    "conditions": a.conditions,
                    "created_at": a.created_at,
                    "recorded_by": a.created_by.get_username(),
                    "grants": [
                        _grant_summary(g, hide_source=source is None and a.request_id.startswith("copy-"))
                        # Only grants for this proceeding: other cases' permissions stay private.
                        for g in a.case_grants
                    ],
                }
                for a in acquisitions
            ],
        }
    )


def _reading_run(request, proceeding, version, latest):
    """An older citation must use the same PDF bytes and page text as its own reading."""
    if "reading" in request.query_params:
        return pinned_reading(request, proceeding, version)
    if "anchor" in request.query_params and version.kind in (
        DocumentVersion.Kind.PDF, DocumentVersion.Kind.DOCX, DocumentVersion.Kind.EMAIL,
    ):
        return cited_reading(request, proceeding, version)
    return latest


@never_cache
@api_view(["GET"])
def version_file(request: Request, code: str, label: str, number: int):
    """?copy=original (default) or ?copy=reading for the OCR reading copy."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    copy = request.query_params.get("copy", "original")
    download = request.query_params.get("download") == "1"
    if copy == "reading":
        runs = ExtractionRun.readings().filter(version=version, status=ExtractionRun.Status.READY)
        if version.kind != DocumentVersion.Kind.PDF:
            runs = runs.filter(rendition__kind__in=[Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF])
        latest = runs.select_related("rendition__blob").order_by("-generation").first()
        run = _reading_run(request, proceeding, version, latest)
        if run is not None and run.rendition_id:
            if (run.rendition.source_version_id != version.pk
                    or run.rendition.kind not in (Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF)):
                raise Http404
            suffix = "fixed PDF rendering" if run.rendition.kind == Rendition.Kind.FIXED_PDF else "OCR reading copy"
            name = version.original_name.rsplit(".", 1)[0] + f" ({suffix}).pdf"
            return blob_response(request, run.rendition.blob, name, inline=not download)
    return blob_response(request, version.blob, version.original_name, inline=not download)


@never_cache
@api_view(["GET"])
def version_text(request: Request, code: str, label: str, number: int) -> Response:
    """Text of the pinned PDF reading or newest READY generation. ?page=N limits to one page."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    latest = ExtractionRun.readings().filter(version=version, status=ExtractionRun.Status.READY).order_by("-generation").first()
    run = _reading_run(request, proceeding, version, latest)
    if run is None:
        if latest is not None:
            return Response({"run": None, "historical": True, "blocks": []})
        return Response({"run": run_summary(latest_run(version)), "blocks": []})
    blocks = run.blocks.all()
    if page := request.query_params.get("page"):
        blocks = blocks.filter(page=serializers.IntegerField(min_value=1, max_value=2**31-1).run_validation(page))
    elif "reading" in request.query_params:
        raise serializers.ValidationError({"detail": "Specify a page of the pinned reading."})
    return Response(
        {
            "run": run_summary(run),
            "historical": run != latest,
            "blocks": [
                {
                    "id": b.id,
                    "page": b.page,
                    "origin": b.origin,
                    "text": b.text,
                    "words": b.words if request.query_params.get("words") == "1" else None,
                    "rotation": b.rotation,
                    **({"line_geometry": True} if b.geometry.get("pdf_review", {}).get("lines") else {}),
                }
                for b in blocks
            ],
        }
    )


@api_view(["POST"])
def retry_extraction(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    run = latest_run(version)
    if run is None or run.status not in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}:
        return Response({"detail": "Only failed or needs-review processing can be retried."}, status=409)
    new_run = jobs.retry(run)
    return Response(run_summary(new_run), status=202)



@api_view(["POST"])
def ocr_extraction(request: Request, code: str, label: str, number: int) -> Response:
    """Run OCR on a PDF or image as a new processing generation. For a PDF every page is OCR'd,
    replacing its text layer in a reading copy; the stored original is never changed."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if version.kind not in jobs.OCR_KINDS:
        return Response({"detail": "OCR applies to PDFs and images."}, status=400)
    run = latest_run(version)
    if run is not None and run.status in {ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING}:
        return Response({"detail": "This file is already being processed."}, status=409)
    with transaction.atomic():
        new_run = jobs.queue_extraction(version, force_ocr=True)
    return Response(run_summary(new_run), status=202)

# ---------------------------------------------------------------- coverage (health screen)

GAP_STATUSES = (ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW, ExtractionRun.Status.UNSUPPORTED)


def _latest_runs(versions=None) -> list[ExtractionRun]:
    """Newest generation per document version (optionally only for some versions)."""
    runs = ExtractionRun.objects.order_by("version_id", "-generation").distinct("version_id")
    if versions is not None:
        runs = runs.filter(version__in=versions)
    return list(runs.select_related("version__evidence_item"))


def coverage_totals() -> dict:
    """Counts of the newest run per version, by status. Numbers only: no titles, labels or proceedings."""
    counts = {s: 0 for s in ExtractionRun.Status.values}
    for status in (
        ExtractionRun.objects.order_by("version_id", "-generation").distinct("version_id").values_list("status", flat=True)
    ):
        counts[status] += 1
    counts["no_run"] = DocumentVersion.objects.filter(extraction_runs__isnull=True).count()
    return counts


def coverage_gaps(proceeding: Proceeding) -> dict:
    """Sources in this proceeding whose text is incomplete, through documents.scope only."""
    from django.db.models import Exists, OuterRef

    visible = scope.visible_acquisitions(proceeding).filter(
        evidence_item=OuterRef("evidence_item"), blob=OuterRef("blob")
    )
    versions = DocumentVersion.objects.filter(Exists(visible))
    counts = {s: 0 for s in ExtractionRun.Status.values}
    gaps = []
    for run in _latest_runs(versions):
        counts[run.status] += 1
        if run.status in GAP_STATUSES:
            v = run.version
            gaps.append(
                {
                    "label": v.evidence_item.label,
                    "title": v.evidence_item.title,
                    "version": v.number,
                    "kind": v.kind,
                    "original_name": v.original_name,
                    "extraction": run_summary(run),
                }
            )
    gaps.sort(key=lambda g: (g["label"], g["version"]))
    return {"proceeding": proceeding.code, "counts": counts, "sources": gaps}
