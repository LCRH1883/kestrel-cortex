"""Correspondence API. Every read resolves through documents.scope for the proceeding in the URL.

Children (attachments, attached messages, archive members) are shown only
when they are themselves visible; a hidden child contributes no name, size,
hash, count or part entry. Thread views show only visible messages and turn
any other parent into a placeholder that carries nothing but the Message-ID
already present in a visible message's own headers.
"""

import re
import uuid

from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases import extensions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.sync.labels import NoLabelBlock
from caseorg_core.extraction.models import ExtractionRun

from .models import AttachmentLetterChoice, CorrespondenceReceiptSettings, ConversationLink, EmailMessage, MimePart
from .services import ingest, receipt, visibility
from .services.first_line import first_lines
from .services.ingest import MailOptions
from .services.search import filter_correspondence, list_filters
from .api_shared import (  # noqa: F401
    PATH_RE, _child_versions, _message_or_404, _proceeding, _secure, _text_blocks, _who,
)
from .api_bodies import correspondence_html, correspondence_part, item_safe  # noqa: F401
from .api_account_forms import (  # noqa: F401
    MailAccountCreateForm, MailAccountImportForm, MailAccountPreviewForm, MailAccountUpdateForm,
    _clean_sent_folders, _serialize_account,
)
from .api_accounts import (  # noqa: F401
    mail_account_archived, mail_account_detail, mail_account_folders, mail_account_graph_sign_in,
    mail_account_import, mail_account_preview, mail_account_start_sync, mail_account_sync_all,
    mail_account_test, mail_accounts, mail_sync_runs,
)
from .api_inbox import (  # noqa: F401
    InboxColumnWidthForm, _attachment_preview_type, _can_read_inbox_attachment, _inbox_attachment_links,
    _private_inbox_message, correspondence_inbox_columns, correspondence_inbox_file, correspondence_inbox_html,
    correspondence_inbox_message, correspondence_inbox_part, outlook_inbox_folders,
)

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_FILES = 50
CHILD_ROLES = {MimePart.Role.ATTACHMENT, MimePart.Role.INLINE, MimePart.Role.EMBEDDED_MESSAGE}
HIDDEN_PARENT = "Parent message is not in this proceeding's collection"


# ---------------------------------------------------------------- import


class MailImportForm(serializers.Serializer):
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=50)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)
    conditions = serializers.CharField(required=False, allow_blank=True)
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
        received_on=data.get("received_on"),
        conditions=data.get("conditions", ""),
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


# ---------------------------------------------------------------- list


@api_view(["GET"])
def correspondence_list(request: Request, code: str) -> Response:
    """?q=&from=&to=&subject=&after=YYYY-MM-DD&before=YYYY-MM-DD&has_attachment=1&privilege=&type=email
    &direction=sent|received&limit=&offset=&attached_letters=1&label=&labels=a,b&sort=-sent
    Oldest first; ``sort=-sent`` is newest first. Undated messages are last either way."""
    proceeding = _proceeding(code)
    p = request.query_params
    include_letters = p.get("attached_letters") == "1"
    base, qs, parsed = filter_correspondence(proceeding, include_attached_letters=include_letters, **list_filters(p))

    if p.get("sort", "") not in {"", "sent", "-sent"}:
        return Response({"detail": "sort must be sent or -sent."}, status=400)
    if p.get("sort") == "-sent":
        qs = qs.order_by(F("sent_at").desc(nulls_last=True), "-id")
    if p.get("label"):
        qs = qs.filter(evidence_item__label=p["label"])
    if "labels" in p:  # only these messages, of the ones the case may see
        labels = [part.strip() for part in p["labels"].split(",") if part.strip()]
        if len(labels) > 500:
            return Response({"detail": "Ask for at most 500 labels."}, status=400)
        qs = qs.filter(evidence_item__label__in=labels)
    total = qs.count()
    try:
        limit = min(max(int(p.get("limit", 200) or 200), 1), 500)
        offset = max(int(p.get("offset", 0) or 0), 0)
    except ValueError:
        return Response({"detail": "limit and offset must be whole numbers."}, status=400)
    rows = list(qs[offset:offset + limit])

    messages = [r.email for r in rows if hasattr(r, "email")]
    attachments = visibility.attachment_counts(proceeding, [msg.id for msg in messages])
    letters = visibility.attached_letters(proceeding, [msg.id for msg in messages]) if include_letters else {}
    lines = first_lines(messages)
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
            "first_line": lines.get(msg.id, "") if msg else "",
            "from": _who(corr),
            "to": _who(corr, ("to",)),
            "sent_at": corr.sent_at,
            "sent_at_reported": corr.sent_at_reported,
            "sent_at_raw": corr.sent_at_raw,
            **({"attached_letters": letters[msg.id]} if msg and msg.id in letters else {}),
            "attachment_count": attachments.get(msg.id, 0) if msg else 0,
            "thread_count": conv_counts.get(msg.conversation_id, 1) if msg and msg.conversation_id else 1,
            "parse_status": msg.parse_status if msg else "",
            "derived": bool(msg and corr.evidence_item_id in derived_items),
            "in_evidence": corr.in_evidence,
            "direction": corr.direction,
        })
    page = {"count": total, "offset": offset, "limit": limit, "results": results}
    if parsed.notices:
        page["notice"] = " ".join(parsed.notices)
    elif parsed.scopes and not total:
        page["notice"] = "No visible correspondence matches these search filters."
    if include_letters:
        page["filter_type"] = parsed.kind
    return Response(page)


# ---------------------------------------------------------------- detail


@api_view(["PATCH"])
def attachment_letter(request: Request, code: str, label: str, path: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    is_letter = request.data.get("is_letter") if isinstance(request.data, dict) else None
    if not isinstance(is_letter, bool):
        return Response({"detail": "Provide boolean 'is_letter'."}, status=400)
    part = next((p for p in visibility.parts(proceeding, msg)
                 if p.path == path and p.child_item_id and p.role == MimePart.Role.ATTACHMENT), None)
    if part is None:
        raise Http404
    AttachmentLetterChoice.objects.update_or_create(
        proceeding=proceeding, part=part, defaults={"is_letter": is_letter},
    )
    return Response({"is_letter": is_letter})


@api_view(["GET"])
def correspondence_detail(request: Request, code: str, label: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    corr = msg.correspondence
    item = corr.evidence_item
    version = msg.native_version
    parts = visibility.parts(proceeding, msg)
    children = _child_versions(proceeding, msg, parts)
    letter_ids = set(visibility.letter_parts(proceeding).filter(message=msg).values_list("pk", flat=True))
    for part in parts:
        if part.path in children and part.role == MimePart.Role.ATTACHMENT:
            children[part.path]["is_letter"] = part.pk in letter_ids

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
        "binder_locations": extensions.placements_for(proceeding, version),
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
        "conversation_id": str(msg.conversation_id) if msg.conversation_id else None,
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
