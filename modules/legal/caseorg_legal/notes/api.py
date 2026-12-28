"""Case notes API: the full list, a new note with its links, its date, its links, and the notes about a record."""

from itertools import islice

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import api as drafts_api
from caseorg_core.drafts import policy, services
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision

from ..arguments.api_records import set_link
from . import service
from .places import record_at

MAX_OPTIONS = 30


def _catalog(request, code):
    return service.NoteCatalog(get_object_or_404(Proceeding, code=code), request.user)


def _private(data, status=200):
    return Response(data, status=status, headers={"Cache-Control": "private, no-store"})


def _note(catalog, note_id):
    return get_object_or_404(service.notes_of(catalog.case), pk=note_id)


def _writable(catalog, user, doc):
    if not policy.Evaluator(user, catalog.case).evaluate(doc.head, policy.UI).allowed:
        raise serializers.ValidationError("This note is read-only while one of its sources is not permitted here.")


class NoteForm(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    content = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False, default="",
                                    max_length=services.MAX_CONTENT_CHARS)
    links = serializers.ListField(child=serializers.CharField(max_length=160), required=False, default=list,
                                  max_length=50)
    noted_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    idempotency_key = serializers.RegexField(drafts_api.KEY_RE)


@api_view(["GET", "POST"])
def notes(request, code):
    catalog = _catalog(request, code)
    if request.method == "POST":
        return _create(request, catalog)
    qs = service.notes_of(catalog.case).exclude(pk__in=service.spare_copies(catalog.case))
    q = request.query_params.get("q", "")[:200].strip()
    found = service.search(service.listing(qs).order_by("-updated_at", "-pk"), q)
    rows = service.rows(request.user, catalog, found)
    if q:  # finding a note by words that are withheld would say the words are there
        rows = [r for r in rows if not r["restricted"]]
    return _private({"notes": rows,
                     "earlier_text": service.earlier_text(catalog.case)})


@transaction.atomic
def _create(request, catalog):
    """A new note, linked to the records given. Sending the same key again returns the note already made
    (``replayed``), as it is now."""
    form = NoteForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    Proceeding.objects.select_for_update(no_key=True).get(pk=catalog.case.pk)  # the same request twice at once
    made = WorkingRevision.objects.filter(
        document__in=service.notes_of(catalog.case), number=1, created_by=request.user,
        idempotency_key=data["idempotency_key"],
    ).select_related("document__proceeding", "document__head").first()
    missing = []
    if made:
        doc = made.document
    else:
        doc = services.create_document(
            proceeding=catalog.case, user=request.user, title=(data.get("title") or "").strip() or service.UNTITLED,
            content=data["content"], origin=WorkingDocument.Origin.BLANK, idempotency_key=data["idempotency_key"],
        )
        if data["noted_at"]:
            WorkingDocument.objects.filter(pk=doc.pk).update(noted_at=data["noted_at"])
            doc.noted_at = data["noted_at"]
        for address in dict.fromkeys(data["links"]):
            try:
                kind, target = catalog.resolve(address)
            except Http404:
                missing.append(address)  # the words are never refused because a record has gone
                continue
            if kind in service.LINKABLE:
                set_link(request.user, catalog.case, ("draft", doc), (kind, target), linked=True)
    visible, evaluator = services.VisibilityCache(catalog.case), policy.Evaluator(request.user, catalog.case)
    payload = drafts_api.document_payload(doc, doc.head, visible, evaluator)
    return _private(payload | {"not_linked": missing, "replayed": bool(made)}, status=200 if made else 201)


class DateForm(serializers.Serializer):
    noted_at = serializers.DateTimeField(allow_null=True)


@api_view(["GET", "PATCH"])
def note_detail(request, code, note_id):
    """One note's list row: its dates and links (its text is read and saved through the drafts API)."""
    catalog = _catalog(request, code)
    doc = _note(catalog, note_id)
    if request.method == "PATCH":
        _writable(catalog, request.user, doc)
        form = DateForm(data=request.data)
        form.is_valid(raise_exception=True)
        # A queryset update leaves updated_at (the last save of the text) alone.
        WorkingDocument.objects.filter(pk=doc.pk).update(noted_at=form.validated_data["noted_at"])
        doc.refresh_from_db(fields=["noted_at"])
    return _private(service.rows(request.user, catalog, [doc])[0])


@api_view(["POST", "DELETE"])
def note_links(request, code, note_id):
    """Link the note to a record ({"target": "claim:A2"}), or take that link off. Both records stay as they are."""
    catalog = _catalog(request, code)
    doc = _note(catalog, note_id)
    _writable(catalog, request.user, doc)
    kind, target = catalog.resolve(request.data.get("target") if isinstance(request.data, dict) else None)
    if kind not in service.LINKABLE:
        raise Http404
    set_link(request.user, catalog.case, ("draft", doc), (kind, target), linked=request.method == "POST")
    return _private(service.rows(request.user, catalog, [doc])[0])


@api_view(["GET"])
def about(request, code):
    """The record at ``source`` (an address such as claim:A2) or ``path`` (the open screen), and the notes on it."""
    catalog = _catalog(request, code)
    if path := request.query_params.get("path"):
        found = record_at(catalog, path[:600])
    else:
        found = catalog.resolve(request.query_params.get("source"))
    if not found or found[0] not in service.LINKABLE:
        return _private({"record": None, "notes": []})
    return _private({"record": catalog.destination(*found),
                     "notes": service.rows(request.user, catalog, service.about(catalog, *found))})


@api_view(["GET"])
def targets(request, code):
    """Records to link a note to: one kind at a time, matched by name or reference."""
    catalog = _catalog(request, code)
    kind = request.query_params.get("kind", "evidence")
    if kind not in service.LINKABLE:
        raise Http404
    options = catalog.search(kind, request.query_params.get("q", "").strip()[:150])
    return _private({"kinds": service.LINKABLE, "options": list(islice(options, MAX_OPTIONS))})


@api_view(["POST"])
def carry_over(request, code):
    """Make the text of the old notes box the case's first note. Asking again changes nothing."""
    catalog = _catalog(request, code)
    doc = service.carry_over(catalog.case, request.user)
    return _private({"id": doc.pk if doc else None}, status=201 if doc else 200)
