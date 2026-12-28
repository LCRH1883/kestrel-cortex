"""What every drafts route shares: the payloads, masked titles, lookups scoped to the proceeding, and refusals."""

import re

from django.shortcuts import get_object_or_404
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.transcripts import places

from . import passages, policy, services, wordfile
from .models import WorkingDocument, WorkingRevision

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
    links = list(rev.links.select_related("version__evidence_item", "anchor__version").order_by("position"))
    places.prime([link.anchor for link in links if link.anchor_id])
    return links


def _link_payloads(rev: WorkingRevision, visible: services.VisibilityCache) -> list[dict]:
    links = _links(rev)
    uses = passages.link_uses(rev, links)
    newer = passages.newer_versions(visible.proceeding, links)
    return [services.link_payload(l, uses[l.id], visible.proceeding.code, visible, newer.get(l.id)) for l in links]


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
        "links": _link_payloads(rev, visible),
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
