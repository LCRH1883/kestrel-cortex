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
from collections import Counter

from django.contrib.auth import get_user_model
from django.db.models import Exists, OuterRef, Q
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
from caseorg_core.documents import scope
from caseorg_core.documents.api import latest_run, run_summary
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.files import blob_response
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

from .connectors import ConnectorError, import_selected, preview_account
from .connectors.base import ENV_VAR_RE
from .models import Correspondence, ConversationLink, EmailMessage, MailAccount, MimePart
from .services import ingest, render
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
    )
    results = []
    for i, upload in enumerate(files):
        rid = request_ids[i] if request_ids else uuid.uuid4().hex
        try:
            out = ingest.import_mail_file(user=request.user, stream=upload, filename=upload.name, request_id=rid,
                                          options=options)
            results.append({**out.__dict__, "status": "replayed" if out.replayed else "imported"})
        except (UnsupportedFile, UploadTooLarge) as exc:
            results.append({"filename": upload.name, "request_id": rid, "status": "error", "errors": [str(exc)]})
    return Response({"proceeding": code or None, "results": results})


# ---------------------------------------------------------------- visibility helpers


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _message_or_404(proceeding: Proceeding, label: str) -> EmailMessage:
    item = scope.item_or_404(proceeding, label)
    msg = (
        EmailMessage.objects.select_related("correspondence__evidence_item", "native_version__blob")
        .filter(correspondence__evidence_item=item)
        .first()
    )
    if msg is None or not scope.visible_versions(proceeding, item).filter(pk=msg.native_version_id).exists():
        raise Http404("No such correspondence in this proceeding")
    return msg


def _visible_item_ids(proceeding: Proceeding, ids) -> set[int]:
    ids = [i for i in ids if i]
    if not ids:
        return set()
    return set(scope.visible_items(proceeding).filter(pk__in=ids).values_list("pk", flat=True))


def _visible_parts(proceeding: Proceeding, msg: EmailMessage) -> list[MimePart]:
    parts = list(msg.parts.select_related("child_item").order_by("order"))
    visible = _visible_item_ids(proceeding, [p.child_item_id for p in parts])
    hidden_paths = [p.path for p in parts if p.child_item_id is not None and p.child_item_id not in visible]
    return [
        p for p in parts
        if not any(p.path == h or p.path.startswith(h + ".") for h in hidden_paths)
    ]


def _child_versions(proceeding, msg: EmailMessage, parts: list[MimePart]) -> dict[str, dict]:
    links = {
        link.locator: link
        for link in FamilyLink.objects.filter(parent_version=msg.native_version).select_related("child_version__blob")
    }
    out = {}
    for part in parts:
        if not part.child_item_id:
            continue
        link = links.get(part.path)
        version = link.child_version if link else None
        if version is None or not scope.visible_versions(proceeding, part.child_item).filter(pk=version.pk).exists():
            continue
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
    """?q=&from=&to=&subject=&after=YYYY-MM-DD&before=YYYY-MM-DD&has_attachment=1&privilege=&type=email&limit=&offset="""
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
    )

    total = qs.count()
    limit = min(max(int(p.get("limit", 200) or 200), 1), 500)
    offset = max(int(p.get("offset", 0) or 0), 0)
    rows = list(qs[offset:offset + limit])

    msg_ids = [r.email.id for r in rows if hasattr(r, "email")]
    parts = list(MimePart.objects.filter(message_id__in=msg_ids, child_item__isnull=False).values_list(
        "message_id", "role", "child_item_id"))
    seen = _visible_item_ids(proceeding, [c for _, _, c in parts])
    attachments = Counter(m for m, role, c in parts if c in seen and role != MimePart.Role.INLINE)
    conv_counts = Counter(
        EmailMessage.objects.filter(correspondence__in=base, conversation__isnull=False)
        .values_list("conversation_id", flat=True)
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
            "derived": bool(msg and not _is_native(msg)),
        })
    return Response({"count": total, "offset": offset, "limit": limit, "results": results})


def _is_native(msg: EmailMessage) -> bool:
    occ = [a.message_occurrence for a in Acquisition.objects.filter(
        evidence_item_id=msg.correspondence.evidence_item_id, message_occurrence__isnull=False
    ).select_related("message_occurrence")]
    return any(o.native for o in occ) if occ else True


# ---------------------------------------------------------------- detail


@api_view(["GET"])
def correspondence_detail(request: Request, code: str, label: str) -> Response:
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    corr = msg.correspondence
    item = corr.evidence_item
    version = msg.native_version
    parts = _visible_parts(proceeding, msg)
    children = _child_versions(proceeding, msg, parts)

    run = (version.extraction_runs.filter(status=ExtractionRun.Status.READY, profile=ingest.TEXT_PROFILE)
           .order_by("-generation").first())
    acquisitions = scope.visible_acquisitions(proceeding).filter(evidence_item=item).select_related(
        "message_occurrence__archive_acquisition__evidence_item")

    occurrences = []
    for acq in acquisitions:
        occ = getattr(acq, "message_occurrence", None)
        container = None
        if occ and occ.archive_acquisition_id:
            parent_item = occ.archive_acquisition.evidence_item
            if _visible_item_ids(proceeding, [parent_item.pk]):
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
    for link in FamilyLink.objects.filter(child_item=item).select_related("parent_version__evidence_item"):
        parent_item = link.parent_version.evidence_item
        if _visible_item_ids(proceeding, [parent_item.pk]):
            parents.append({"label": parent_item.label, "title": parent_item.title, "locator": link.locator,
                            "role": link.role})

    return Response({"label": item.label, "parents": parents, "children": _family_tree(proceeding, msg, 0)})


def _family_tree(proceeding, msg: EmailMessage, depth: int) -> list[dict]:
    parts = _visible_parts(proceeding, msg)
    children = _child_versions(proceeding, msg, parts)
    out = []
    for part in parts:
        info = children.get(part.path)
        if not info:
            continue
        node = {"path": part.path, "role": part.role, "filename": part.filename, **info, "children": []}
        same = (
            scope.visible_items(proceeding)
            .filter(versions__blob__sha256=info["sha256"])
            .exclude(label=info["label"])
            .values_list("label", flat=True)
            .distinct()
        )
        node["same_bytes_as"] = sorted(same)[:20]
        if part.role == MimePart.Role.EMBEDDED_MESSAGE and depth < 10:
            inner = EmailMessage.objects.filter(correspondence__evidence_item=part.child_item).first()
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
                correspondence__evidence_item__in=scope.visible_items(proceeding),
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

    parts = MimePart.objects.filter(message_id__in=by_id.keys(), child_item__isnull=False).values_list(
        "message_id", "role", "child_item_id")
    seen = _visible_item_ids(proceeding, [c for _, _, c in parts])
    counts = Counter(m for m, role, c in parts if c in seen and role != MimePart.Role.INLINE)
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
    parts = _visible_parts(proceeding, msg)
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
    part = next((p for p in _visible_parts(proceeding, msg) if p.path == path), None)
    if part is None:
        raise Http404("No such part")
    if part.child_item_id:
        info = _child_versions(proceeding, msg, [part]).get(path)
        if info is None:
            raise Http404("No such part")
        link = FamilyLink.objects.select_related("child_version__blob").get(
            parent_version=msg.native_version, locator=path)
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


# ---------------------------------------------------------------- mail accounts


class MailAccountCreateForm(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=MailAccount.Kind.choices)
    host = serializers.CharField(required=False, allow_blank=True, max_length=255)
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535, default=993)
    use_tls = serializers.BooleanField(required=False, default=True)
    username = serializers.CharField(required=False, allow_blank=True, max_length=320)
    secret_env_var = serializers.CharField(max_length=120)
    tenant_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    default_folder = serializers.CharField(required=False, allow_blank=True, max_length=200)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    enabled = serializers.BooleanField(required=False, default=True)

    def validate_secret_env_var(self, value: str) -> str:
        clean = value.strip()
        if not ENV_VAR_RE.match(clean):
            raise serializers.ValidationError(
                "Must be an environment variable name (letters, digits, underscore; never a raw password or token)."
            )
        return clean

    def validate(self, attrs: dict) -> dict:
        kind = attrs.get("kind")
        host = (attrs.get("host") or "").strip()
        if kind == MailAccount.Kind.IMAP and not host:
            raise serializers.ValidationError({"host": "Host is required for IMAP accounts (e.g. imap.gmail.com)."})
        if kind == MailAccount.Kind.MICROSOFT_GRAPH and not host:
            attrs["host"] = "graph.microsoft.com"
        if not (attrs.get("default_folder") or "").strip():
            attrs["default_folder"] = "Inbox" if kind == MailAccount.Kind.MICROSOFT_GRAPH else "INBOX"
        return attrs


class MailAccountPreviewForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=200)
    query = serializers.CharField(required=False, allow_blank=True, max_length=300)
    since = serializers.CharField(required=False, allow_blank=True, max_length=40)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=200, default=50)


class MailAccountImportForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=200)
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
        "host": acc.host,
        "port": acc.port,
        "use_tls": acc.use_tls,
        "username": acc.username,
        "secret_env_var": acc.secret_env_var,
        "secret_configured": bool(acc.secret_env_var and os.environ.get(acc.secret_env_var)),
        "tenant_id": acc.tenant_id,
        "client_id": acc.client_id,
        "default_folder": acc.default_folder,
        "custodian": acc.custodian,
        "enabled": acc.enabled,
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
        rows = MailAccount.objects.prefetch_related("sync_states").all()
        return Response({"results": [_serialize_account(a) for a in rows]})
    form = MailAccountCreateForm(data=request.data)
    form.is_valid(raise_exception=True)
    acc = MailAccount.objects.create(created_by=request.user, **form.validated_data)
    return Response(_serialize_account(acc), status=201)


@api_view(["DELETE"])
def mail_account_detail(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(MailAccount, pk=account_id)
    acc.delete()
    return Response(status=204)


@api_view(["POST"])
def mail_account_preview(request: Request, account_id: int) -> Response:
    """Preview messages from a mail account without importing anything."""
    acc = get_object_or_404(MailAccount, pk=account_id)
    form = MailAccountPreviewForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = preview_account(
            acc,
            folder=data.get("folder") or None,
            query=data.get("query") or "",
            since=data.get("since") or None,
            limit=data.get("limit") or 50,
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def mail_account_import(request: Request, account_id: int, code: str | None = None) -> Response:
    """Import selected messages from a mail account into a proceeding (or Inbox if no proceeding)."""
    acc = get_object_or_404(MailAccount, pk=account_id)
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
            remote_ids=data["remote_ids"],
        )
    except ConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response({"proceeding": proceeding.code if proceeding else None, **result})
