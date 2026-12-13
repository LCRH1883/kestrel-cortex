"""Correspondence API. Every read resolves through documents.scope for the proceeding in the URL.

Children (attachments, attached messages, archive members) are shown only
when they are themselves visible; a hidden child contributes no name, size,
hash, count or part entry. Thread views show only visible messages and turn
any other parent into a placeholder that carries nothing but the Message-ID
already present in a visible message's own headers.
"""

import os
import re
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.binders import services as binder_services
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, scope
from caseorg_core.documents.api import latest_run, run_summary
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.files import blob_response
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.sync.labels import NoLabelBlock
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from .connectors import (
    ConnectorError,
    import_selected,
    list_account_folders,
    normalize_tags,
    preview_account,
    sync_allowed_folders,
    test_account_connection,
)
from .connectors.base import ENV_VAR_RE
from .connectors import graph_oauth
from .jobs import serialize_graph_sync, start_graph_sync
from .models import (
    Correspondence,
    CorrespondenceReceiptSettings,
    ConversationLink,
    EmailMessage,
    InboxColumnPreferences,
    MailAccount,
    MailArchivedMessage,
    MailSyncRun,
    MimePart,
)
from .services import inbox_folders, ingest, receipt, render, sent_folders, visibility
from .services.ingest import MailOptions
from .services.search import filter_correspondence

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PATH_RE = re.compile(r"^\d+(\.\d+){0,20}$")
MAX_FILES = 50
CHILD_ROLES = {MimePart.Role.ATTACHMENT, MimePart.Role.INLINE, MimePart.Role.EMBEDDED_MESSAGE}
HIDDEN_PARENT = "Parent message is not in this proceeding's collection"


# ---------------------------------------------------------------- import


class MailImportForm(serializers.Serializer):
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=50)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    method = serializers.ChoiceField(Acquisition.Method.choices, required=False)
    batch_request_id = serializers.CharField(required=False, allow_blank=True, max_length=64)
    in_evidence = serializers.BooleanField(required=False, default=False)
    destination = serializers.ChoiceField(choices=["evidence", ingest.AREA], required=False)


@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_mail_files(request: Request) -> Response:
    """multipart: files[] (or file), request_ids[] (one per file, same order), proceeding ("" = Inbox)."""
    form = MailImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    files = request.FILES.getlist("files") or request.FILES.getlist("file")
    if not files:
        return Response({"detail": "Choose at least one file."}, status=400)
    if len(files) > MAX_FILES:
        return Response({"detail": f"Import at most {MAX_FILES} files at a time."}, status=400)
    request_ids = request.data.getlist("request_ids") or request.data.getlist("request_id")
    if request_ids and len(request_ids) != len(files):
        return Response({"detail": "Send one request_id per file."}, status=400)
    if any(not REQUEST_ID_RE.match(r) for r in request_ids):
        return Response({"detail": "request_id must be 8-64 letters, digits, - or _."}, status=400)
    code = (data.get("proceeding") or "").strip()
    proceeding = get_object_or_404(Proceeding, code=code) if code else None
    options = MailOptions(
        proceeding=proceeding,
        received_from=data.get("received_from", ""),
        custodian=data.get("custodian", ""),
        method=data.get("method") or Acquisition.Method.OTHER,
        batch_request_id=data.get("batch_request_id", ""),
        # Everything imported here is correspondence. "As evidence" (or the old destination=evidence) adds a separate
        # evidence copy of each message or letter; the original stays in Correspondence.
        in_evidence=bool(data["in_evidence"] or data.get("destination") == "evidence"),
    )
    results = []
    for i, upload in enumerate(files):
        rid = request_ids[i] if request_ids else uuid.uuid4().hex
        try:
            out = ingest.import_mail_file(user=request.user, stream=upload, filename=upload.name, request_id=rid,
                                          options=options)
            results.append({**out.__dict__, "status": "replayed" if out.replayed else "imported"})
        except (UnsupportedFile, UploadTooLarge, NoLabelBlock) as exc:
            results.append({"filename": upload.name, "request_id": rid, "status": "error", "errors": [str(exc)]})
    return Response({"proceeding": code or None, "results": results})


# ---------------------------------------------------------------- visibility helpers


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _message_or_404(proceeding: Proceeding, label: str) -> EmailMessage:
    item = scope.item_or_404(proceeding, label)
    if item.area != ingest.AREA:
        raise Http404("No such correspondence in this proceeding")
    msg = (
        EmailMessage.objects.select_related("correspondence__evidence_item", "native_version__blob")
        .filter(correspondence__evidence_item=item)
        .first()
    )
    if msg is None or not scope.visible_versions(proceeding, item).filter(pk=msg.native_version_id).exists():
        raise Http404("No such correspondence in this proceeding")
    return msg


def _child_versions(proceeding, msg: EmailMessage, parts: list[MimePart]) -> dict[str, dict]:
    links = {
        link.locator: link
        for link in visibility.child_links(proceeding).filter(
            parent_version=msg.native_version
        ).select_related("child_version__blob")
    }
    out = {}
    for part in parts:
        if not part.child_item_id:
            continue
        link = links.get(part.path)
        if not link or link.child_item_id != part.child_item_id:
            continue
        version = link.child_version
        out[part.path] = {
            "label": part.child_item.label,
            "title": part.child_item.title,
            "version": version.number,
            "kind": version.kind,
            "media_type": version.blob.media_type,
            "size": version.blob.size,
            "sha256": version.blob.sha256,
            "extraction": run_summary(latest_run(version)),
            "occurrence": link.occurrence,
            "binder_locations": binder_services.placements_for(proceeding, version),
        }
    return out


def _who(corr: Correspondence, roles=("from",)) -> list[dict]:
    return [
        {"name": p.display_name, "address": p.address}
        for p in corr.participants.all()
        if p.role in roles
    ]


# ---------------------------------------------------------------- list


@api_view(["GET"])
def correspondence_list(request: Request, code: str) -> Response:
    """?q=&from=&to=&subject=&after=YYYY-MM-DD&before=YYYY-MM-DD&has_attachment=1&privilege=&type=email
    &direction=sent|received&limit=&offset="""
    proceeding = _proceeding(code)
    p = request.query_params
    has_att_raw = p.get("has_attachment")
    has_att = True if has_att_raw in {"1", "true"} else (False if has_att_raw in {"0", "false"} else None)
    base, qs, _ = filter_correspondence(
        proceeding,
        q=p.get("q", ""),
        from_q=p.get("from", ""),
        to_q=p.get("to", ""),
        subject_q=p.get("subject", ""),
        after=p.get("after", ""),
        before=p.get("before", ""),
        has_attachment=has_att,
        privilege=p.get("privilege", ""),
        kind=p.get("type", ""),
        direction=p.get("direction", ""),
    )

    total = qs.count()
    limit = min(max(int(p.get("limit", 200) or 200), 1), 500)
    offset = max(int(p.get("offset", 0) or 0), 0)
    rows = list(qs[offset:offset + limit])

    messages = [r.email for r in rows if hasattr(r, "email")]
    attachments = visibility.attachment_counts(proceeding, [msg.id for msg in messages])
    conversations = {msg.conversation_id for msg in messages if msg.conversation_id}
    conv_counts = dict(
        base.filter(email__conversation_id__in=conversations).order_by()
        .values_list("email__conversation_id").annotate(total=Count("pk"))
    )
    derived_items = set(
        scope.visible_acquisitions(proceeding).filter(
            evidence_item_id__in=[r.evidence_item_id for r in rows], message_occurrence__isnull=False,
            blob_id=F("evidence_item__correspondence__email__native_version__blob_id"),
        )
        .order_by().values("evidence_item_id").annotate(native=Count("pk", filter=Q(message_occurrence__native=True)))
        .filter(native=0).values_list("evidence_item_id", flat=True)
    )

    results = []
    for corr in rows:
        msg = getattr(corr, "email", None)
        results.append({
            "label": corr.evidence_item.label,
            "type": corr.type,
            "subject": corr.subject,
            "from": _who(corr),
            "to": _who(corr, ("to",)),
            "sent_at": corr.sent_at,
            "sent_at_reported": corr.sent_at_reported,
            "sent_at_raw": corr.sent_at_raw,
            "attachment_count": attachments.get(msg.id, 0) if msg else 0,
            "thread_count": conv_counts.get(msg.conversation_id, 1) if msg and msg.conversation_id else 1,
            "parse_status": msg.parse_status if msg else "",
            "derived": bool(msg and corr.evidence_item_id in derived_items),
            "in_evidence": corr.in_evidence,
            "direction": corr.direction,
        })
    return Response({"count": total, "offset": offset, "limit": limit, "results": results})


# ---------------------------------------------------------------- detail


@api_view(["GET"])
def correspondence_detail(request: Request, code: str, label: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    corr = msg.correspondence
    item = corr.evidence_item
    version = msg.native_version
    parts = visibility.parts(proceeding, msg)
    children = _child_versions(proceeding, msg, parts)

    run = (version.extraction_runs.filter(status=ExtractionRun.Status.READY, profile=ingest.TEXT_PROFILE)
           .order_by("-generation").first())
    acquisitions = scope.visible_acquisitions(proceeding).filter(evidence_item=item, blob_id=version.blob_id).select_related(
        "message_occurrence__archive_acquisition__evidence_item")

    occurrences = []
    for acq in acquisitions:
        occ = getattr(acq, "message_occurrence", None)
        container = None
        if occ and occ.archive_acquisition_id:
            parent_item = occ.archive_acquisition.evidence_item
            if scope.visible_acquisitions(proceeding).filter(pk=occ.archive_acquisition_id).exists():
                container = parent_item.label
        occurrences.append({
            "acquisition_id": acq.id,
            "original_filename": acq.original_filename,
            "received_from": acq.received_from,
            "imported_at": acq.created_at,
            "derivation": occ.derivation if occ else "native",
            "derivation_label": occ.get_derivation_display() if occ else "Native file as received",
            "native": occ.native if occ else True,
            "archive_locator": occ.archive_locator if occ and container else "",
            "container_label": container,
            "retrieval_method": occ.retrieval_method if occ else "file_import",
            "parser_warnings": occ.parser_warnings if occ else [],
        })

    deemed = receipt.deemed_date_for_correspondence(corr)

    return Response({
        "label": item.label,
        "title": item.title,
        "type": corr.type,
        "subject": corr.subject,
        "sent_at": corr.sent_at,
        "sent_at_reported": corr.sent_at_reported,
        "sent_at_raw": corr.sent_at_raw,
        "date_precision": corr.date_precision,
        "tz_offset_minutes": corr.tz_offset_minutes,
        "received_at": corr.received_at,
        "deemed_received_date": deemed.date.isoformat() if deemed else None,
        "deemed_received_note": deemed.reason if deemed else "",
        "deemed_received_rolled": deemed.rolled if deemed else False,
        # The day it was sent, in the receipt settings' time zone (used for mail the owner sent).
        "sent_date": sent.isoformat() if (sent := receipt.local_sent_date(corr)) else None,
        "in_evidence": corr.in_evidence,
        # Its evidence copies (Mark as evidence), newest first.
        "evidence_copies": list(
            scope.visible_items(proceeding).filter(copied_from=item, area="", trashed_at__isnull=True)
            .order_by("-id").values_list("label", flat=True)
        ),
        "direction": corr.direction,
        "custodian": corr.custodian,
        "message_id": msg.message_id,
        "message_id_raw": msg.message_id_raw,
        "in_reply_to": msg.in_reply_to,
        "references": msg.references,
        "parse_status": msg.parse_status,
        "parse_status_label": msg.get_parse_status_display(),
        "parse_message": msg.parse_message,
        "parser_version": msg.parser_version,
        "defects": msg.defects,
        "participants": [
            {
                "role": p.role,
                "display_name": p.display_name,
                "address": p.address,
                "party": {"id": p.party_id, "name": p.party.name} if p.party_id else None,
                "party_verified": p.party_verified,
            }
            for p in corr.participants.select_related("party")
        ],
        "headers": msg.headers,
        "native": {
            "version": version.number,
            "original_name": version.original_name,
            "kind": version.kind,
            "media_type": version.blob.media_type,
            "size": version.blob.size,
            "sha256": version.blob.sha256,
            "stored_at": version.created_at,
            "has_reading_copy": bool(run and run.rendition_id),
            "page_count": run.page_count if run else None,
        },
        "binder_locations": binder_services.placements_for(proceeding, version),
        "occurrences": occurrences,
        "parts": [
            {
                "path": p.path,
                "parent": p.parent.path if p.parent_id else None,
                "content_type": p.content_type,
                "content_type_detected": p.content_type_detected,
                "disposition": p.disposition,
                "filename": p.filename,
                "filename_raw": p.filename_raw,
                "content_id": p.content_id,
                "charset": p.charset,
                "transfer_encoding": p.transfer_encoding,
                "size": p.size,
                "sha256": p.sha256,
                "role": p.role,
                "note": p.note,
                "child": children.get(p.path),
            }
            for p in parts
        ],
        "attachments": [
            {"path": p.path, "role": p.role, "filename": p.filename, **children[p.path]}
            for p in parts
            if p.path in children
        ],
        "text": {
            "run_id": run.id if run else None,
            "blocks": [
                {
                    "id": b.id,
                    "order": b.order,
                    "segment": b.geometry.get("segment", "body"),
                    "part": b.geometry.get("part", ""),
                    "start": b.geometry.get("start"),
                    "end": b.geometry.get("end"),
                    "text": b.text,
                }
                for b in (run.blocks.filter(page__isnull=True).order_by("order") if run else [])
            ],
        },
        "has_html": any(p.role == MimePart.Role.BODY_HTML for p in parts),
    })


@api_view(["GET"])
def correspondence_headers(request: Request, code: str, label: str) -> Response:
    msg = _message_or_404(_proceeding(code), label)
    return Response({"raw": msg.raw_header_block, "headers": msg.headers, "defects": msg.defects})


@api_view(["GET"])
def correspondence_family(request: Request, code: str, label: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    item = msg.correspondence.evidence_item

    # Containers this item was extracted from, only if visible here.
    parents = []
    links = FamilyLink.objects.filter(child_item=item, child_version=msg.native_version,
                                      parent_version__in=scope.all_visible_versions(proceeding))
    for link in links.select_related("parent_version__evidence_item"):
        parent_item = link.parent_version.evidence_item
        parents.append({"label": parent_item.label, "title": parent_item.title, "locator": link.locator,
                        "role": link.role})

    return Response({"label": item.label, "parents": parents, "children": _family_tree(proceeding, msg, 0)})


def _family_tree(proceeding, msg: EmailMessage, depth: int) -> list[dict]:
    parts = visibility.parts(proceeding, msg)
    children = _child_versions(proceeding, msg, parts)
    out = []
    for part in parts:
        info = children.get(part.path)
        if not info:
            continue
        node = {"path": part.path, "role": part.role, "filename": part.filename, **info, "children": []}
        same = (
            scope.all_visible_versions(proceeding)
            .filter(blob__sha256=info["sha256"])
            .exclude(evidence_item__label=info["label"])
            .order_by("evidence_item__label")
            .values_list("evidence_item__label", flat=True)
            .distinct()[:20]
        )
        node["same_bytes_as"] = list(same)
        if part.role == MimePart.Role.EMBEDDED_MESSAGE and depth < 10:
            inner = EmailMessage.objects.filter(
                correspondence__evidence_item=part.child_item, native_version__evidence_item=part.child_item,
                native_version__number=info["version"],
            ).first()
            if inner:
                node["children"] = _family_tree(proceeding, inner, depth + 1)
        out.append(node)
    return out


@api_view(["GET"])
def correspondence_conversation(request: Request, code: str, label: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    if msg.conversation_id is None:
        members = [msg]
    else:
        members = list(
            EmailMessage.objects.filter(
                conversation_id=msg.conversation_id,
                correspondence__in=visibility.mailbox(proceeding),
            ).select_related("correspondence__evidence_item")
        )
    by_id = {m.id: m for m in members}
    links = ConversationLink.objects.filter(source_id__in=by_id.keys()).order_by("id")

    edges, placeholders = [], {}
    for link in links:
        target = by_id.get(link.target_id)
        if target is None:
            # Unknown or not visible here: identical placeholder either way, and only for parent links,
            # whose reference id is already in the visible message's own headers.
            if link.basis != ConversationLink.Basis.HEADER or link.type == ConversationLink.Type.RELATED:
                continue
            if not link.target_reference:
                continue
            placeholders[link.target_reference] = {"reference": link.target_reference, "note": HIDDEN_PARENT}
        edges.append({
            "source": by_id[link.source_id].correspondence.evidence_item.label,
            "target": target.correspondence.evidence_item.label if target else None,
            "missing_reference": None if target else link.target_reference,
            "type": link.type,
            "basis": link.basis,
            "confidence": link.confidence,
            "confirmed": link.confirmed,
            "note": link.note if target else HIDDEN_PARENT,
        })
    edges = _dedupe(edges)

    counts = visibility.attachment_counts(proceeding, by_id.keys())
    members.sort(key=lambda m: (m.correspondence.sent_at is None, m.correspondence.sent_at or 0, m.id))
    return Response({
        "label": msg.correspondence.evidence_item.label,
        "messages": [
            {
                "label": m.correspondence.evidence_item.label,
                "subject": m.correspondence.subject,
                "from": _who(m.correspondence),
                "sent_at": m.correspondence.sent_at,
                "sent_at_reported": m.correspondence.sent_at_reported,
                "message_id": m.message_id,
                "attachment_count": counts.get(m.id, 0),
                "current": m.id == msg.id,
            }
            for m in members
        ],
        "links": edges,
        "missing": list(placeholders.values()),
    })


def _dedupe(edges: list[dict]) -> list[dict]:
    seen, out = set(), []
    for e in edges:
        key = (e["source"], e["target"], e["missing_reference"], e["type"], e["basis"])
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


# ---------------------------------------------------------------- safe HTML and part bytes


def _secure(resp: HttpResponse) -> HttpResponse:
    resp["Content-Security-Policy"] = render.CSP
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Referrer-Policy"] = "no-referrer"
    resp["Cache-Control"] = "private, no-store"
    resp["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


@require_GET
@xframe_options_sameorigin
def correspondence_html(request, code: str, label: str) -> HttpResponse:
    """Sanitized HTML body (or escaped plain text) as a standalone sandboxed document."""
    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    if msg.parse_status not in {EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL}:
        page = render.plain_document(msg.parse_message or "This message has no readable content.")
        return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))

    parsed = ingest.parse_stored(msg)
    parts = visibility.parts(proceeding, msg)
    visible_paths = {p.path for p in parts}
    children = _child_versions(proceeding, msg, parts)
    by_cid = {}
    for p in parts:
        if p.content_id and p.path in children and children[p.path]["media_type"].startswith("image/"):
            by_cid[p.content_id.strip().strip("<>").strip()] = p.path

    def resolve(cid: str):
        path = by_cid.get(cid.strip("<>").strip())
        if not path:
            return None
        token = render.part_token(request.user.id, code, label, path)
        return render.part_url(code, label, path, token)

    html_part = next((p for p in parsed.parts if p.role == "body_html" and p.path in visible_paths), None)
    if html_part is not None:
        from .parsers.eml import _decode_payload

        page = render.document(render.sanitize(_decode_payload(html_part), resolve))
    else:
        text = "\n".join(b.text for b in _text_blocks(msg) if b.geometry.get("segment") != "header")
        page = render.plain_document(text or "(no body text)")
    return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))


def _text_blocks(msg: EmailMessage):
    run = (msg.native_version.extraction_runs.filter(status=ExtractionRun.Status.READY, profile=ingest.TEXT_PROFILE)
           .order_by("-generation").first())
    return list(run.blocks.all()) if run else []


@require_GET
def correspondence_part(request, code: str, label: str, path: str) -> HttpResponse:
    """Decoded bytes of one visible MIME part. Session sign-in, or a short-lived token bound to this part
    (images inside the sandboxed viewer have an opaque origin and carry no session cookie)."""
    if not PATH_RE.match(path):
        raise Http404
    if not request.user.is_authenticated:
        user_id = render.check_part_token(request.GET.get("t", ""), code, label, path)
        if user_id is None or not get_user_model().objects.filter(pk=user_id, is_active=True).exists():
            return HttpResponse(status=403)
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    part = next((p for p in visibility.parts(proceeding, msg) if p.path == path), None)
    if part is None:
        raise Http404("No such part")
    if part.child_item_id:
        link = get_object_or_404(visibility.child_links(proceeding).select_related("child_version__blob"),
                                 parent_version=msg.native_version, child_item_id=part.child_item_id, locator=path)
        return blob_response(request, link.child_version.blob, part.filename or f"part-{path}",
                             inline=request.GET.get("download") != "1")
    if part.role not in {MimePart.Role.BODY_TEXT, MimePart.Role.BODY_HTML}:
        raise Http404("No such part")
    parsed = ingest.parse_stored(msg)
    found = next((p for p in parsed.parts if p.path == path), None)
    if found is None or found.payload is None:
        raise Http404("No such part")
    # Never serve a body as live HTML: plain text, downloaded.
    resp = HttpResponse(found.payload, content_type=f"text/plain; charset={found.charset or 'utf-8'}")
    resp["Content-Disposition"] = f'attachment; filename="{item_safe(label)}-part-{path}.txt"'
    return _secure(resp)


def item_safe(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", label)[:40] or "message"


@api_view(["GET", "PATCH"])
def receipt_settings(request: Request) -> Response:
    """Read or update the deemed correspondence receipt cutoff time and timezone."""
    cfg = CorrespondenceReceiptSettings.current()
    if request.method == "PATCH":
        data = request.data if isinstance(request.data, dict) else {}
        if "enabled" in data:
            cfg.enabled = bool(data["enabled"])
        if "roll_weekends" in data:
            cfg.roll_weekends = bool(data["roll_weekends"])
        elif "weekdays_only" in data:
            cfg.roll_weekends = bool(data["weekdays_only"])
        if "cutoff_time" in data:
            raw_cutoff = str(data["cutoff_time"] or "").strip()
            try:
                receipt.parse_cutoff(raw_cutoff)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)
            cfg.cutoff_time = raw_cutoff
        if "timezone" in data:
            raw_tz = str(data["timezone"] or "").strip()
            try:
                receipt.parse_timezone(raw_tz)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)
            cfg.timezone = raw_tz
        cfg.save()
    return Response(receipt.serialize_receipt_settings(cfg))


# ---------------------------------------------------------------- mail accounts


class MailAccountCreateForm(serializers.Serializer):
    proceeding = serializers.SlugRelatedField(
        slug_field="code", queryset=Proceeding.objects.all(), required=False, allow_null=True
    )
    name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=MailAccount.Kind.choices)
    host = serializers.CharField(required=False, allow_blank=True, max_length=255)
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535, default=993)
    use_tls = serializers.BooleanField(required=False, default=True)
    username = serializers.CharField(required=False, allow_blank=True, max_length=320)
    secret_env_var = serializers.CharField(max_length=120, required=False, allow_blank=True)
    tenant_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_secret = serializers.CharField(required=False, write_only=True, allow_blank=True, max_length=2048)
    default_folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320, default="")
    allowed_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        default=list,
        max_length=100,
    )
    sent_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        default=list,
        max_length=100,
    )
    required_tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(
        choices=MailAccount.TagMatchMode.choices,
        required=False,
        default=MailAccount.TagMatchMode.ANY,
    )
    auto_apply_tags = serializers.BooleanField(required=False, default=True)
    auto_sync = serializers.BooleanField(required=False, default=False)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    enabled = serializers.BooleanField(required=False, default=True)

    def validate_secret_env_var(self, value: str) -> str:
        clean = value.strip()
        if clean and not ENV_VAR_RE.match(clean):
            raise serializers.ValidationError(
                "Must be an environment variable name (letters, digits, underscore; never a raw password or token)."
            )
        return clean

    def validate_allowed_folders(self, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    def validate_required_tags(self, value: list[str]) -> list[str]:
        return normalize_tags(value)

    def validate(self, attrs: dict) -> dict:
        kind = attrs.get("kind")
        host = (attrs.get("host") or "").strip()
        if attrs.get("client_secret") and (kind != MailAccount.Kind.MICROSOFT_GRAPH or attrs.get("secret_env_var")):
            raise serializers.ValidationError({"client_secret": "Use the client secret value for a Graph application connection."})
        if kind == MailAccount.Kind.IMAP and not attrs.get("secret_env_var"):
            raise serializers.ValidationError({"secret_env_var": "Set the IMAP password environment variable."})
        if attrs.get("auto_sync"):
            raise serializers.ValidationError({"auto_sync": "Connect Microsoft before enabling automatic sync."})
        if kind == MailAccount.Kind.IMAP and not host:
            raise serializers.ValidationError({"host": "Host is required for IMAP accounts (e.g. imap.gmail.com)."})
        if kind == MailAccount.Kind.MICROSOFT_GRAPH and not host:
            attrs["host"] = "graph.microsoft.com"
        if not (attrs.get("default_folder") or "").strip():
            attrs["default_folder"] = "Inbox" if kind == MailAccount.Kind.MICROSOFT_GRAPH else "INBOX"
        attrs["shared_mailbox"] = (attrs.get("shared_mailbox") or "").strip()
        attrs["sent_folders"] = _clean_sent_folders(kind, attrs.get("allowed_folders") or [], attrs.get("sent_folders") or [])
        return attrs


def _clean_sent_folders(kind: str, allowed: list[str], sent: list[str], *, strict: bool = True) -> list[str]:
    """Sent folders must be among the selected folders. IMAP with no selection allows any folder."""
    imap = kind != MailAccount.Kind.MICROSOFT_GRAPH
    norm = (lambda value: value.casefold()) if imap else (lambda value: value)
    chosen = {norm(folder) for folder in allowed}
    clean = list(dict.fromkeys(folder.strip() for folder in sent if folder.strip()))
    if imap and not allowed:
        return clean
    outside = [folder for folder in clean if norm(folder) not in chosen]
    if outside and strict:
        raise serializers.ValidationError({"sent_folders": "Mark only selected folders as sent mail."})
    return [folder for folder in clean if norm(folder) in chosen]


class MailAccountUpdateForm(serializers.Serializer):
    proceeding = serializers.SlugRelatedField(
        slug_field="code", queryset=Proceeding.objects.all(), required=False, allow_null=True
    )
    name = serializers.CharField(required=False, max_length=200)
    host = serializers.CharField(required=False, allow_blank=True, max_length=255)
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535)
    use_tls = serializers.BooleanField(required=False)
    username = serializers.CharField(required=False, allow_blank=True, max_length=320)
    secret_env_var = serializers.CharField(required=False, max_length=120, allow_blank=True)
    tenant_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_secret = serializers.CharField(required=False, write_only=True, allow_blank=True, max_length=2048)
    default_folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    allowed_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        max_length=100,
    )
    sent_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        max_length=100,
    )
    required_tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    auto_apply_tags = serializers.BooleanField(required=False)
    auto_sync = serializers.BooleanField(required=False)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    enabled = serializers.BooleanField(required=False)

    def validate_secret_env_var(self, value: str) -> str:
        clean = value.strip()
        if clean and not ENV_VAR_RE.match(clean):
            raise serializers.ValidationError(
                "Must be an environment variable name (letters, digits, underscore; never a raw password or token)."
            )
        return clean

    def validate_allowed_folders(self, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    def validate_required_tags(self, value: list[str]) -> list[str]:
        return normalize_tags(value)

    def validate_shared_mailbox(self, value: str) -> str:
        return value.strip()


class MailAccountPreviewForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    query = serializers.CharField(required=False, allow_blank=True, max_length=300)
    since = serializers.CharField(required=False, allow_blank=True, max_length=40)
    tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    hide_archived = serializers.BooleanField(required=False, default=False)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=200, default=50)
    cursor = serializers.CharField(required=False, allow_blank=True, max_length=16384)


class MailAccountImportForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    remote_ids = serializers.ListField(
        child=serializers.CharField(max_length=500),
        min_length=1,
        max_length=100,
    )


def _serialize_account(acc: MailAccount) -> dict:
    return {
        "id": acc.id,
        "name": acc.name,
        "kind": acc.kind,
        "kind_label": acc.get_kind_display(),
        "proceeding": acc.proceeding.code if acc.proceeding_id else None,
        "host": acc.host,
        "port": acc.port,
        "use_tls": acc.use_tls,
        "username": acc.username,
        "secret_env_var": acc.secret_env_var,
        "secret_configured": bool(acc.secret_env_var and os.environ.get(acc.secret_env_var)),
        "tenant_id": acc.tenant_id,
        "client_id": acc.client_id,
        "default_folder": acc.default_folder,
        "shared_mailbox": acc.shared_mailbox,
        "allowed_folders": acc.allowed_folders or [],
        "sent_folders": acc.sent_folders or [],
        "required_tags": acc.required_tags or [],
        "tag_match_mode": acc.tag_match_mode,
        "auto_apply_tags": acc.auto_apply_tags,
        "auto_sync": acc.auto_sync,
        "graph_connected": bool(acc.graph_tokens),
        "client_secret_configured": bool(acc.graph_client_secret),
        "custodian": acc.custodian,
        "enabled": acc.enabled,
        "archived_count": acc.archived_messages.count(),
        "created_at": acc.created_at,
        "updated_at": acc.updated_at,
        "sync_states": [
            {
                "folder": st.folder,
                "uidvalidity": st.uidvalidity,
                "last_uid": st.last_uid,
                "last_synced_at": st.last_synced_at,
                "last_error": st.last_error,
            }
            for st in acc.sync_states.all()
        ],
    }


@api_view(["GET", "POST"])
def mail_accounts(request: Request) -> Response:
    """List or create read-only mail accounts. Never returns raw secrets."""
    if request.method == "GET":
        rows = MailAccount.objects.filter(created_by=request.user).select_related("proceeding").prefetch_related("sync_states")
        return Response({"results": [_serialize_account(a) for a in rows]})
    form = MailAccountCreateForm(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    client_secret = values.pop("client_secret", "")
    if client_secret:
        try:
            values["graph_client_secret"] = graph_oauth.encrypt_client_secret(
                client_secret=client_secret, tenant_id=values.get("tenant_id", ""),
                client_id=values.get("client_id", ""), mailbox=values["shared_mailbox"],
            )
        except ConnectorError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
    acc = MailAccount.objects.create(created_by=request.user, **values)
    return Response(_serialize_account(acc), status=201)


@api_view(["PATCH", "DELETE"])
@transaction.atomic
def mail_account_detail(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(MailAccount.objects.select_for_update(), pk=account_id, created_by=request.user)
    if request.method == "PATCH":
        form = MailAccountUpdateForm(data=request.data)
        form.is_valid(raise_exception=True)
        client_secret = form.validated_data.pop("client_secret", "")
        if client_secret and acc.kind != MailAccount.Kind.MICROSOFT_GRAPH:
            return Response({"detail": "Client secrets are available for Graph application connections."}, status=400)
        if acc.kind == MailAccount.Kind.MICROSOFT_GRAPH:
            changed = {key for key, value in form.validated_data.items() if getattr(acc, key) != value}
            identity_fields = {"shared_mailbox", "tenant_id", "client_id", "secret_env_var"}
            app_fields = {"tenant_id", "client_id", "secret_env_var"}
            if changed & app_fields and (acc.graph_tokens or acc.graph_client_secret):
                return Response({"detail": "Create a new connection to change the Entra application."}, status=400)
            if acc.archived_messages.exists() and (
                changed & identity_fields or ("proceeding" in changed and acc.proceeding_id)
            ):
                return Response({"detail": "Create a new connection to change the mailbox, credentials, or case."},
                                status=400)
            if client_secret:
                if acc.secret_env_var or acc.graph_identity:
                    return Response({"detail": "Create a new connection to use an Entra client secret."}, status=400)
                try:
                    acc.graph_client_secret = graph_oauth.encrypt_client_secret(
                        client_secret=client_secret, tenant_id=form.validated_data.get("tenant_id", acc.tenant_id),
                        client_id=form.validated_data.get("client_id", acc.client_id),
                        mailbox=form.validated_data.get("shared_mailbox", acc.shared_mailbox),
                    )
                except ConnectorError as exc:
                    return Response({"detail": str(exc)}, status=exc.status_code)
                acc.graph_tokens = ""
            if "shared_mailbox" in changed:
                if acc.graph_client_secret and not form.validated_data["shared_mailbox"]:
                    return Response({"detail": "Set the application connection's mailbox address."}, status=400)
                form.validated_data.update(allowed_folders=[], sent_folders=[], folder_paths={}, auto_sync=False)
                acc.graph_tokens = ""
            if form.validated_data.get("auto_sync") and not (
                (acc.graph_tokens or acc.graph_client_secret)
                and form.validated_data.get("allowed_folders", acc.allowed_folders)
            ):
                return Response({"detail": "Connect Microsoft and select folders first."}, status=400)
            if changed & (identity_fields | {"required_tags", "tag_match_mode", "proceeding"}):
                acc.sync_states.update(delta_link="")
        if acc.kind == MailAccount.Kind.IMAP and (
            not form.validated_data.get("secret_env_var", acc.secret_env_var) or form.validated_data.get("auto_sync")
        ):
            return Response({"detail": "IMAP needs a password environment variable and uses manual sync."}, status=400)
        data = form.validated_data
        if "sent_folders" in data or "allowed_folders" in data:
            # Folders taken out of the selection stop counting as sent mail.
            data["sent_folders"] = _clean_sent_folders(
                acc.kind, data.get("allowed_folders", acc.allowed_folders or []),
                data.get("sent_folders", acc.sent_folders or []), strict="sent_folders" in data,
            )
        sent_changed = data.get("sent_folders", acc.sent_folders) != acc.sent_folders
        for field_name, val in data.items():
            setattr(acc, field_name, val)
        acc.save()
        if sent_changed:
            sent_folders.refresh_directions(acc)
        return Response(_serialize_account(acc))
    acc.delete()
    return Response(status=204)


@api_view(["POST"])
@transaction.atomic
def mail_account_graph_sign_in(request: Request, account_id: int) -> Response:
    account = get_object_or_404(MailAccount.objects.select_for_update(), pk=account_id,
                                created_by=request.user, kind=MailAccount.Kind.MICROSOFT_GRAPH)
    if account.graph_client_secret:
        return Response({"detail": "Use Test for this application connection."}, status=400)
    if not account.graph_tokens and account.archived_messages.exists():
        return Response({"detail": "Create a new Graph connection to replace a legacy token."}, status=400)
    key = f"graph-sign-in-{account_id}"
    try:
        if request.data.get("action") == "start":
            flow, public = graph_oauth.begin(account)
            request.session[key] = flow
            return Response(public)
        if request.data.get("action") != "complete" or key not in request.session:
            return Response({"detail": "Start Microsoft sign-in first."}, status=400)
        flow, connected = graph_oauth.finish(account, request.session[key])
        if connected:
            request.session.pop(key, None)
        else:
            request.session[key] = flow
        return Response({"connected": connected})
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)


@api_view(["GET"])
def mail_account_folders(request: Request, account_id: int) -> Response:
    """List folders (including shared mailbox/namespace folders) for a mail account."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    shared_mailbox = request.GET.get("shared_mailbox")
    try:
        result = list_account_folders(
            acc,
            shared_mailbox=shared_mailbox if shared_mailbox is not None else None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_preview(request: Request, account_id: int) -> Response:
    """Preview messages from a mail account without importing anything."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    form = MailAccountPreviewForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = preview_account(
            acc,
            folder=data.get("folder") or None,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in request.data else None,
            query=data.get("query") or "",
            since=data.get("since") or None,
            tags=data.get("tags") or None,
            tag_match_mode=data.get("tag_match_mode") or None,
            hide_archived=bool(data.get("hide_archived", False)),
            limit=data.get("limit") or 50,
            cursor=data.get("cursor", ""),
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_import(request: Request, account_id: int, code: str | None = None) -> Response:
    """Import selected messages from a mail account into a proceeding (or Inbox if no proceeding)."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    proceeding = _proceeding(code) if code else None
    form = MailAccountImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = import_selected(
            request.user,
            proceeding,
            acc,
            folder=data.get("folder") or None,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in request.data else None,
            remote_ids=data["remote_ids"],
            tags=data.get("tags") or None,
            tag_match_mode=data.get("tag_match_mode") or None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response({"proceeding": proceeding.code if proceeding else None, **result})


@api_view(["POST"])
def mail_account_test(request: Request, account_id: int) -> Response:
    """Strictly read-only connection test for a mail account."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    shared = request.data.get("shared_mailbox") if isinstance(request.data, dict) else None
    try:
        result = test_account_connection(
            acc,
            shared_mailbox=shared if shared is not None else None,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_sync_all(request: Request, account_id: int, code: str | None = None) -> Response:
    """Archive-only batch sync across all allowed folders (or default folder) matching required tags."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    proceeding = _proceeding(code) if code else None
    data = request.data if isinstance(request.data, dict) else {}
    limit = serializers.IntegerField(min_value=1, max_value=200).run_validation(data.get("limit_per_folder", 100))
    since = serializers.CharField(allow_blank=True, max_length=40).run_validation(data.get("since", ""))
    try:
        result = sync_allowed_folders(
            request.user,
            proceeding,
            acc,
            shared_mailbox=data["shared_mailbox"] if "shared_mailbox" in data else None,
            since=since or None,
            limit_per_folder=limit,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response({"proceeding": proceeding.code if proceeding else None, **result})


@api_view(["GET"])
def mail_sync_runs(request: Request) -> Response:
    rows = MailSyncRun.objects.filter(account__created_by=request.user).select_related("account").order_by("-updated_at")
    return Response({"results": [serialize_graph_sync(row) for row in rows]})


class InboxColumnWidthForm(serializers.Serializer):
    column = serializers.ChoiceField(["from", "subject", "sent", "label", "kind", "status", "proceedings", "flags", "added"])
    width = serializers.IntegerField(min_value=56, max_value=1200)


@api_view(["GET", "PATCH"])
def correspondence_inbox_columns(request: Request) -> Response:
    if request.method == "GET":
        widths = InboxColumnPreferences.objects.filter(user=request.user).values_list("widths", flat=True).first()
        return Response({"widths": widths or {}})
    form = InboxColumnWidthForm(data=request.data)
    form.is_valid(raise_exception=True)
    with transaction.atomic():
        prefs, _ = InboxColumnPreferences.objects.select_for_update().get_or_create(user=request.user)
        prefs.widths[form.validated_data["column"]] = form.validated_data["width"]
        prefs.save(update_fields=["widths"])
    return Response({"widths": prefs.widths})


@api_view(["GET"])
def outlook_inbox_folders(request: Request) -> Response:
    return Response({"results": inbox_folders.inbox_folders(
        request.user,
        proceeding=request.query_params.get("proceeding", "").strip(),
        unassigned=request.query_params.get("no_case") == "1",
    )})


def _private_inbox_message(user, acquisition_id: int) -> EmailMessage:
    acq = get_object_or_404(
        Acquisition.objects.select_related("evidence_item__correspondence__email__native_version"),
        pk=acquisition_id, evidence_item__area=ingest.AREA, evidence_item__trashed_at__isnull=True,
        evidence_item__correspondence__email__native_version__blob_id=F("blob_id"),
    )
    msg = acq.evidence_item.correspondence.email
    if not policy.decide(user, None, acquisition=acq, version=msg.native_version, destination=policy.REVIEW).allowed:
        raise Http404
    return msg


def _inbox_attachment_links(msg: EmailMessage):
    return FamilyLink.objects.filter(
        parent_version=msg.native_version, child_item__trashed_at__isnull=True,
        child_version__evidence_item=F("child_item"),
        role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE],
    ).select_related("child_item", "child_version__blob", "child_acquisition")


def _can_read_inbox_attachment(user, link: FamilyLink) -> bool:
    acq = link.child_acquisition
    if acq and (acq.evidence_item_id != link.child_item_id or acq.blob_id != link.child_version.blob_id):
        return False
    return policy.decide(user, None, item=link.child_item, version=link.child_version,
                         acquisition=acq, destination=policy.REVIEW).allowed


def _attachment_preview_type(media_type: str) -> str | None:
    if media_type == "application/pdf":
        return "pdf"
    if media_type in {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}:
        return "image"
    if media_type == "text/plain":
        return "text"
    return None


@api_view(["GET"])
def correspondence_inbox_message(request: Request, acquisition_id: int) -> Response:
    """Read an acquired email and its stored attachments in private inbox review."""
    msg = _private_inbox_message(request.user, acquisition_id)
    corr = msg.correspondence
    blocks = _text_blocks(msg)
    response = Response({
        "subject": corr.subject,
        "sent_at": corr.sent_at,
        "participants": list(corr.participants.filter(role__in=["from", "sender", "to", "cc"]).values(
            "role", "display_name", "address",
        )),
        "headers": "\n".join(b.text for b in blocks if b.geometry.get("segment") == "header"),
        "body": "\n".join(b.text for b in blocks if b.geometry.get("segment") not in {"header", "page"}),
        "has_html": msg.parts.filter(role=MimePart.Role.BODY_HTML).exists(),
        "parse_message": msg.parse_message,
        "attachments": [
            {"path": link.locator, "filename": link.filename or link.child_version.original_name,
             "size": link.child_version.blob.size, "preview": _attachment_preview_type(link.child_version.blob.media_type)}
            for link in _inbox_attachment_links(msg) if _can_read_inbox_attachment(request.user, link)
        ],
    })
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@xframe_options_sameorigin
def correspondence_inbox_html(request, acquisition_id: int) -> HttpResponse:
    from .parsers.eml import _decode_payload

    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    msg = _private_inbox_message(request.user, acquisition_id)
    html = msg.parse_status in {EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL}
    part = next((p for p in ingest.parse_stored(msg).parts if p.role == MimePart.Role.BODY_HTML and p.payload), None) if html else None
    page = (render.document(render.sanitize(_decode_payload(part), lambda cid: None)) if part
            else render.plain_document(msg.parse_message or "No formatted message body."))
    return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))


@api_view(["GET"])
@xframe_options_sameorigin
def correspondence_inbox_part(request: Request, acquisition_id: int, path: str) -> HttpResponse:
    if not PATH_RE.fullmatch(path):
        raise Http404
    msg = _private_inbox_message(request.user, acquisition_id)
    link = get_object_or_404(_inbox_attachment_links(msg), locator=path)
    if not _can_read_inbox_attachment(request.user, link):
        raise Http404
    blob = link.child_version.blob
    inline = request.query_params.get("download") != "1" and _attachment_preview_type(blob.media_type) is not None
    return blob_response(request, blob, link.filename or link.child_version.original_name, inline=inline)


@api_view(["GET"])
@xframe_options_sameorigin
def correspondence_inbox_file(request: Request, acquisition_id: int) -> HttpResponse:
    """The stored file of a letter (or any other correspondence that is not an email) in private inbox review, so it
    can be read before it is sorted to a case. ?download=1 saves it instead."""
    acq = get_object_or_404(
        Acquisition.objects.select_related("evidence_item", "blob"),
        pk=acquisition_id, evidence_item__area=ingest.AREA, evidence_item__trashed_at__isnull=True,
    )
    version = acq.evidence_item.versions.filter(blob_id=acq.blob_id).order_by("-number").first()
    if version is None or not policy.decide(request.user, None, acquisition=acq, version=version,
                                            destination=policy.REVIEW).allowed:
        raise Http404
    inline = request.query_params.get("download") != "1" and _attachment_preview_type(acq.blob.media_type) is not None
    return blob_response(request, acq.blob, acq.original_filename or version.original_name, inline=inline)


@api_view(["POST"])
def mail_account_start_sync(request: Request, account_id: int) -> Response:
    data = request.data if isinstance(request.data, dict) else {}
    since = serializers.CharField(allow_blank=True, max_length=40).run_validation(data.get("since", ""))
    mailbox = serializers.CharField(allow_blank=True, max_length=320).run_validation(
        data["shared_mailbox"],
    ) if "shared_mailbox" in data else None
    try:
        run = start_graph_sync(request.user, account_id, mailbox=mailbox, since=since or None)
    except MailAccount.DoesNotExist as exc:
        raise Http404 from exc
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(serialize_graph_sync(run), status=202)


@api_view(["GET"])
def mail_account_archived(request: Request, account_id: int) -> Response:
    """List durable archive-only ledger rows for a mail account (shows in-app vs locally deleted)."""
    acc = get_object_or_404(MailAccount, pk=account_id, created_by=request.user)
    folder = (request.GET.get("folder") or "").strip()
    q = (request.GET.get("q") or "").strip()
    try:
        limit = int(request.GET.get("limit") or 100)
    except ValueError:
        limit = 100
    limit = max(1, min(limit, 200))

    qs = MailArchivedMessage.objects.filter(account=acc)
    proc_code = (request.GET.get("proceeding") or "").strip()
    if proc_code:
        proceeding = _proceeding(proc_code)
        visible_labels = list(scope.visible_items(proceeding).values_list("label", flat=True))
        qs = qs.filter(evidence_label__in=visible_labels)
    if folder:
        qs = qs.filter(folder=folder)
    if q:
        qs = qs.filter(
            Q(evidence_label__icontains=q)
            | Q(message_id_header__icontains=q)
            | Q(folder__icontains=q)
            | Q(remote_id__icontains=q)
        )
    total = qs.count()
    rows = list(qs[:limit])
    labels = [r.evidence_label for r in rows if r.evidence_label]
    existing_labels = set(
        Correspondence.objects.filter(evidence_item__label__in=labels).values_list(
            "evidence_item__label", flat=True
        )
    )
    return Response(
        {
            "account_id": acc.id,
            "total": total,
            "items": [
                {
                    "id": r.id,
                    "folder": r.folder,
                    "remote_id": r.remote_id,
                    "message_id_header": r.message_id_header,
                    "evidence_label": r.evidence_label,
                    "still_in_app": bool(r.evidence_label and r.evidence_label in existing_labels),
                    "archived_at": r.archived_at,
                }
                for r in rows
            ],
        }
    )


@api_view(["PATCH"])
@transaction.atomic
def correspondence_evidence_status(request: Request, code: str, label: str) -> Response:
    """Mark a correspondence email as evidence ({in_evidence: true}): an email filed as correspondence (COR-) stays
    there and gets an evidence copy (EV-), returned as ``evidence_label``. {in_evidence: false} only clears the mark;
    an evidence copy already made stays in Evidence (it is its own file)."""
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    corr = msg.correspondence
    if "in_evidence" not in request.data or not isinstance(request.data.get("in_evidence"), bool):
        return Response({"detail": "Provide boolean 'in_evidence'."}, status=400)
    include_attachments = request.data.get("include_attachments", False)
    if not isinstance(include_attachments, bool):
        return Response({"detail": "Provide boolean 'include_attachments'."}, status=400)
    evidence_label = ""
    attachments = []
    if request.data["in_evidence"]:
        evidence_label = ingest.mark_as_evidence(
            corr, user=request.user, proceeding=proceeding, version=msg.native_version,
        ).label
        if include_attachments:
            for child in _child_versions(proceeding, msg, visibility.parts(proceeding, msg)).values():
                item = scope.item_or_404(proceeding, child["label"])
                version = scope.visible_versions(proceeding, item).get(number=child["version"])
                copy = copies.evidence_copy(item, user=request.user, proceeding=proceeding, version=version)
                attachments.append({"source_label": child["label"], "evidence_label": copy.label})
    else:
        corr.in_evidence = False
        corr.save(update_fields=["in_evidence"])
    return Response({"label": corr.evidence_item.label, "in_evidence": corr.in_evidence,
                     "evidence_label": evidence_label, "attachments": attachments})
