"""Evidence details API (CF3): one item's details and suggestion, bulk edit with preview and Undo, placeholders.

Every item is resolved through ``documents.scope`` for the proceeding in the URL; an item this case may not see
answers 404 (single) or is listed as ``missing`` (bulk), the same as one that does not exist.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import details, embedded_meta, item_columns, placeholders, scope
from .api import REQUEST_ID_RE
from .intake import ImportMeta
from .models import Acquisition


def _latest_version(proceeding, item):
    return scope.visible_versions(proceeding, item).select_related("blob__volume").order_by("-number").first()


def _payload(proceeding, item) -> dict:
    row = details.stored_for([item.pk]).get(item.pk)
    stored = details.stored_values(row, item)
    derived = details.derived_for([item]).get(item.pk)
    latest = _latest_version(proceeding, item)
    suggestion = None if derived else embedded_meta.suggestion(
        latest, stored, list(row.dismissed_suggestions) if row else []
    )
    return {
        "label": item.label,
        "stored": stored,
        "details": details.effective(stored, derived),
        # "email", "letter", "fax" or "chat" when those fields are read from that record (shown read-only).
        "derived_from": derived["from"] if derived else None,
        "locked": list(details.DERIVED_FIELDS) if derived else [],
        "suggestion": suggestion,
        "placeholder": latest is None and placeholders.is_placeholder(item),
        "events": details.event_counts(proceeding, [item.pk]).get(item.pk, 0),
        **item_columns.extra(proceeding, [item]).get(item.pk, {}),
    }


@api_view(["GET", "PATCH"])
def evidence_details(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    if request.method == "PATCH":
        try:
            changes = details.clean(request.data)
        except details.DetailsError as exc:
            return Response({"detail": str(exc)}, status=400)
        derived = details.derived_for([item]).get(item.pk)
        locked = sorted(set(changes) & set(details.DERIVED_FIELDS)) if derived else []
        if locked:
            return Response({"detail": f"These come from the {derived['from']} and cannot be typed over: "
                                       f"{', '.join(f.replace('_', ' ') for f in locked)}."}, status=400)
        details.apply(item, changes, user=request.user, proceeding=proceeding)
    return Response(_payload(proceeding, item))


@api_view(["POST"])
def dismiss_suggestion(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    fingerprint = str(request.data.get("fingerprint", ""))[:64]
    if not fingerprint:
        return Response({"detail": "Say which suggestion to dismiss."}, status=400)
    details.dismiss(item, fingerprint, user=request.user)
    return Response(_payload(proceeding, item))


class BulkInput(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField(max_length=30), max_length=5000, required=False)
    changes = serializers.DictField(required=False)
    preview = serializers.BooleanField(required=False, default=False)
    # Undo: {label: {field: earlier value}} exactly as a previous answer's ``before``.
    restore = serializers.DictField(child=serializers.DictField(), required=False)


def _visible(proceeding, labels) -> dict:
    # Own items last, so they win over a shared item with the same number.
    items = scope.own_first(scope.visible_items(proceeding), proceeding).reverse().filter(label__in=labels)
    return {item.label: item for item in items}


@api_view(["POST"])
def bulk_details(request: Request, code: str) -> Response:
    """Set the same details on many items, or put back what an earlier change replaced.

    ``{labels, changes, preview?}`` answers ``{changed, unchanged, missing, locked, before}``; with ``preview`` nothing
    is saved. ``{restore: {label: {field: value}}}`` is the Undo of a previous answer's ``before``."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = BulkInput(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        if "restore" in data:
            plan = {label: details.clean(values) for label, values in data["restore"].items()}
        else:
            changes = details.clean(data.get("changes") or {})
            if not changes:
                return Response({"detail": "Choose at least one detail to change."}, status=400)
            plan = {label: changes for label in data.get("labels") or []}
    except details.DetailsError as exc:
        return Response({"detail": str(exc)}, status=400)
    items = _visible(proceeding, list(plan))
    derived = details.derived_for(items.values())
    stored = details.stored_for([i.pk for i in items.values()])
    out = {"changed": [], "unchanged": [], "missing": sorted(set(plan) - set(items)), "locked": [], "before": {},
           "preview": data["preview"]}
    with transaction.atomic():
        for label in sorted(items):
            item, changes = items[label], plan[label]
            from_record = derived.get(item.pk)
            if from_record and set(changes) & set(details.DERIVED_FIELDS):
                out["locked"].append(label)
                changes = {k: v for k, v in changes.items() if k not in details.DERIVED_FIELDS}
            if data["preview"]:
                current = details.stored_values(stored.get(item.pk), item)
                before = {k: current[k] for k, v in changes.items() if current[k] != v}
            else:
                before, _ = details.apply(item, changes, user=request.user, proceeding=proceeding)
            if before:
                out["changed"].append(label)
                out["before"][label] = before
            else:
                out["unchanged"].append(label)
    return Response(out)


class PlaceholderInput(serializers.Serializer):
    title = serializers.CharField(max_length=300)
    description = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    request_id = serializers.RegexField(REQUEST_ID_RE)
    method = serializers.ChoiceField(Acquisition.Method.choices, required=False)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)


@api_view(["POST"])
def add_placeholder(request: Request, code: str) -> Response:
    """A physical item with no file (an original held in a safe, a USB stick): an evidence label and its source."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = PlaceholderInput(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = placeholders.create(
            user=request.user, proceeding=proceeding, title=data["title"], request_id=data["request_id"],
            description=data.get("description", ""),
            meta=ImportMeta(method=data.get("method") or Acquisition.Method.OTHER,
                            received_from=data.get("received_from", ""), received_on=data.get("received_on")),
        )
    except placeholders.PlaceholderError as exc:
        return Response({"detail": str(exc)}, status=409 if "request ID" in str(exc) else 400)
    item = result.item
    if not scope.visible_items(proceeding).filter(pk=item.pk).exists():
        return Response({"detail": "This request ID is already in use."}, status=409)
    return Response({"label": item.label, "title": item.title, "placeholder": True, "replayed": result.replayed},
                    status=200 if result.replayed else 201)
