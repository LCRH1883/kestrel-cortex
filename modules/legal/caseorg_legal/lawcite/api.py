"""Citation API: format, picker search, table of authorities. Every route is scoped to the proceeding in the URL."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.authorities.models import Authority, AuthorityPinpoint
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import api as drafts_api
from caseorg_core.drafts import policy
from caseorg_core.drafts.models import WorkingDocument
from caseorg_legal.legislation.models import Section

from . import services


def _error(exc: services.CiteError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _id(value) -> int | None:
    value = str(value or "").strip()
    return int(value) if value.isdigit() and len(value) < 18 else None


def _flag(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


@api_view(["GET"])
def cite_format(request: Request, code: str) -> Response:
    """?authority=<id>[&pinpoint=<id>][&form=full|short][&short_name=][&establish_short=1] or ?section=<id>[&form=].

    Without a saved pinpoint: &pin_kind=para|page&pin_start=[&pin_end=]. A paragraph number is accepted when the app
    read it with certainty in the copy, or when the person typed it (&typed=1). A page is always typed.
    """
    proceeding = get_object_or_404(Proceeding, code=code)
    qp = request.query_params
    form = qp.get("form") or "full"
    if form not in ("full", "short"):
        return Response({"detail": "form must be full or short."}, status=400)
    try:
        if qp.get("authority"):
            authority = get_object_or_404(Authority, id=_id(qp.get("authority")) or 0)
            pin = None
            if qp.get("pinpoint"):
                pin = get_object_or_404(AuthorityPinpoint, id=_id(qp.get("pinpoint")) or 0, authority=authority)
            elif qp.get("pin_start"):
                pin = services.unsaved_pinpoint(
                    proceeding, authority, request.user, kind=qp.get("pin_kind") or "para", start=qp["pin_start"],
                    end=qp.get("pin_end", ""), typed=_flag(qp.get("typed")),
                )
            return Response(services.format_authority(
                proceeding, authority, pin, form=form, short_name=qp.get("short_name", "")[:120],
                establish_short=_flag(qp.get("establish_short")),
            ))
        if qp.get("section"):
            section = get_object_or_404(Section.objects.select_related("instrument"), id=_id(qp.get("section")) or 0)
            return Response(services.format_section(proceeding, section, form=form))
    except services.CiteError as exc:
        return _error(exc)
    return Response({"detail": "Give an authority or a section."}, status=400)


@api_view(["GET"])
def cite_search(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    qp = request.query_params
    return Response(services.search(proceeding, (qp.get("q") or "")[:300], qp.get("kind") or "all"))


def _document(proceeding: Proceeding, draft_id: int) -> WorkingDocument:
    return get_object_or_404(WorkingDocument.objects.select_related("head"), proceeding=proceeding, pk=draft_id)


@api_view(["GET"])
def draft_authorities(request: Request, code: str, draft_id: int) -> Response:
    """Table of authorities for the draft's current revision."""
    proceeding = get_object_or_404(Proceeding, code=code)
    doc = _document(proceeding, draft_id)
    head = doc.head
    decision = policy.evaluate(request.user, proceeding, head, policy.UI)
    text = None
    if not decision.allowed:
        if doc.format == WorkingDocument.Format.DOCX:
            return drafts_api._blocked(decision, "its file is withheld")
        text = policy.mask_text(head.text, head, decision)
    out = services.table_of_authorities(proceeding, doc, head, text)
    out["revision"] = head.number
    return Response(out)


class InsertForm(serializers.Serializer):
    position = serializers.ChoiceField(["end", "start"], default="end")
    heading = serializers.CharField(max_length=200, required=False, allow_blank=True)
    parent_revision = serializers.IntegerField(min_value=1, required=False)
    idempotency_key = serializers.RegexField(drafts_api.KEY_RE, required=False)


@api_view(["POST"])
def insert_authorities(request: Request, code: str, draft_id: int) -> Response:
    """Save a new revision of a Markdown draft with the table added; 409 when the parent is not the head."""
    proceeding = get_object_or_404(Proceeding, code=code)
    doc = _document(proceeding, draft_id)
    if doc.format == WorkingDocument.Format.DOCX:
        return Response({"detail": "A table can't be inserted into a Word draft here. Copy it instead."}, status=400)
    visible, ev = drafts_api._ctx(request, proceeding)
    decision = ev.evaluate(doc.head, policy.UI)
    if not decision.allowed:
        return drafts_api._blocked(
            decision, "it is read-only until the source is permitted again or its use is approved"
        )
    form = InsertForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result, toa = services.insert_toa(
            proceeding=proceeding, doc=doc, user=request.user, position=data["position"],
            heading=data.get("heading") or services.TOA_HEADING, parent_revision=data.get("parent_revision"),
            idempotency_key=data.get("idempotency_key"),
        )
    except services.CiteError as exc:
        return _error(exc)
    doc.refresh_from_db()
    if result.conflict:
        return Response(
            {
                "detail": (
                    f"This note changed elsewhere (now revision {result.head.number}). "
                    f"The text with the table was kept as revision {result.revision.number}."
                ),
                "head_revision": result.head.number,
                "saved_revision": result.revision.number,
                "replayed": result.replayed,
            },
            status=409,
        )
    payload = drafts_api.document_payload(doc, drafts_api._revision(doc, result.revision.number), visible, ev)
    payload["replayed"] = result.replayed
    payload["authorities"] = toa
    return Response(payload)
