"""Links from a block of a note to a case item, and the notes that point at an item."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import policy
from .api_shared import _blocked, _document, _proceeding, _safe_title, draft_url
from .models import NoteBlockLink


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
