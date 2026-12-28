"""Productions API: productions, editions, entries, format, preflight, freeze, manifest, exports, deliveries ("Record
that I sent this"), status, redaction.

Every route takes the case code from the URL; productions, editions and entries are looked up inside that case,
so an id from another case is a 404. Evidence references go through documents.scope (another case's items, or
items this case may not use, are a 404). Permissions: signed-in users, as for the binders API.
"""

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from . import export, preflight, redaction, services
from .models import Format, Production, ProductionDelivery, ProductionEdition, ProductionEntry, RedactionConfirmation


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _edition(proceeding, edition_id: int) -> ProductionEdition:
    return get_object_or_404(ProductionEdition.objects.select_related("production__proceeding", "frozen_by"),
                             pk=edition_id, production__proceeding=proceeding)


def _error(exc: Exception) -> Response:
    body = {"detail": str(exc)}
    if isinstance(exc, services.PreflightFailed):
        body["preflight"] = exc.result
    return Response(body, status=409 if isinstance(exc, services.FrozenEditionError) else 400)


def entry_dict(entry: ProductionEntry, visible: set[int]) -> dict:
    available = entry.version_id in visible
    return {
        "id": entry.id,
        "order": entry.order,
        "label": entry.item.label,
        "title": entry.item.title if available else "Not available in this case",
        "available": available,
        "version": entry.version.number,
        "format": entry.format,
        "format_label": entry.get_format_display(),
        "production_number": entry.production_number or None,
        "page_count": entry.page_count,
        "bates_pages": entry.bates_pages if available else [],
    }


def edition_dict(edition: ProductionEdition, *, entries: bool = False) -> dict:
    out = {
        "id": edition.id,
        "production_id": edition.production_id,
        "number": edition.number,
        "status": edition.status,
        "status_label": edition.get_status_display(),
        "frozen": edition.is_frozen,
        "frozen_at": edition.frozen_at,
        "frozen_by": edition.frozen_by.get_username() if edition.frozen_by else None,
        "format_default": edition.format_default,
        "manifest_sha256": edition.manifest_sha256,
        "entry_count": edition.entries.count(),
        "created_at": edition.created_at,
        # The first time the user recorded sending it; None means "Not recorded as sent".
        "sent_on": services.first_sent_on(edition) if edition.is_frozen else None,
    }
    if entries:
        proceeding = edition.production.proceeding
        rows = list(edition.entries.select_related("item", "version").order_by("order", "id"))
        visible = set(scope.all_visible_versions(proceeding).filter(
            pk__in=[r.version_id for r in rows]).values_list("pk", flat=True))
        out["entries"] = [entry_dict(r, visible) for r in rows]
        out["withdrawn"] = services.withdrawn(edition)
        out["deliveries"] = [delivery_dict(d) for d in edition.deliveries.select_related("recorded_by")
                             .order_by("delivered_on", "recorded_at", "id")]
    return out


def delivery_dict(row: ProductionDelivery) -> dict:
    return {"id": row.id, "delivered_on": row.delivered_on, "method": row.method,
            "method_label": row.get_method_display(), "recipient": row.recipient, "note": row.note,
            "recorded_by": row.recorded_by.get_username(), "recorded_at": row.recorded_at}


def production_dict(production: Production) -> dict:
    return {
        "id": production.id,
        "title": production.title,
        "recipient": production.recipient,
        "created_at": production.created_at,
        "editions": [edition_dict(e) for e in production.editions.select_related("frozen_by").order_by("number")],
    }


# --------------------------------------------------------------- productions


class ProductionForm(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    recipient = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    format_default = serializers.ChoiceField(Format.choices, required=False, default=Format.PDF)


@api_view(["GET", "POST"])
def productions(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "POST":
        form = ProductionForm(data=request.data)
        form.is_valid(raise_exception=True)
        production = services.create_production(proceeding, user=request.user, **form.validated_data)
        return Response(production_dict(production), status=201)
    return Response([production_dict(p) for p in proceeding.productions.order_by("created_at", "id")])


@api_view(["GET"])
def production_detail(request: Request, code: str, production_id: int) -> Response:
    proceeding = _proceeding(code)
    production = get_object_or_404(Production, pk=production_id, proceeding=proceeding)
    return Response(production_dict(production))


class EditionForm(serializers.Serializer):
    copy_from = serializers.IntegerField(required=False, allow_null=True)


@api_view(["GET", "POST"])
def production_editions(request: Request, code: str, production_id: int) -> Response:
    """GET: the editions. POST {copy_from?}: a new draft edition, optionally starting from an earlier one."""
    proceeding = _proceeding(code)
    production = get_object_or_404(Production, pk=production_id, proceeding=proceeding)
    if request.method == "GET":
        return Response([edition_dict(e) for e in production.editions.select_related("frozen_by").order_by("number")])
    form = EditionForm(data=request.data)
    form.is_valid(raise_exception=True)
    copy_from = None
    if form.validated_data.get("copy_from"):
        copy_from = get_object_or_404(ProductionEdition, pk=form.validated_data["copy_from"], production=production)
    try:
        edition = services.new_edition(production, copy_from=copy_from)
    except services.ProductionError as exc:
        return _error(exc)
    return Response(edition_dict(edition, entries=True), status=201)


# --------------------------------------------------------------- one edition


class FormatForm(serializers.Serializer):
    format_default = serializers.ChoiceField(Format.choices)
    apply_to_all = serializers.BooleanField(required=False, default=False)


@api_view(["GET", "PATCH"])
def edition_detail(request: Request, code: str, edition_id: int) -> Response:
    """GET: the edition with its entries. PATCH {format_default, apply_to_all?}: the edition's format."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    if request.method == "PATCH":
        form = FormatForm(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            services.set_format(edition, form.validated_data["format_default"],
                                apply_to_all=form.validated_data["apply_to_all"])
        except services.ProductionError as exc:
            return _error(exc)
        edition.refresh_from_db()
    return Response(edition_dict(edition, entries=True))


class EntryForm(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    format = serializers.ChoiceField(Format.choices, required=False, allow_null=True)


@api_view(["POST"])
def edition_entries(request: Request, code: str, edition_id: int) -> Response:
    """POST {label, version?, format?}: add an evidence version (the latest one this case may use by default)."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    form = EntryForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if data.get("version"):
        version = scope.version_or_404(proceeding, data["label"], data["version"])
    else:
        item = scope.item_or_404(proceeding, data["label"])
        version = scope.visible_versions(proceeding, item).order_by("-number").first()
        if version is None:
            return Response({"detail": f"{item.label} has no version this case may use."}, status=400)
    try:
        entry = services.add_entry(edition, version, format=data.get("format"))
    except services.ProductionError as exc:
        return _error(exc)
    return Response(entry_dict(entry, {version.pk}), status=201)


class BatesPageForm(serializers.Serializer):
    page = serializers.IntegerField(min_value=1)
    identifier = serializers.CharField(max_length=80)


class EntryEditForm(serializers.Serializer):
    format = serializers.ChoiceField(Format.choices, required=False)
    bates_pages = BatesPageForm(many=True, required=False, max_length=2000)

    def validate(self, attrs):
        if len(attrs) != 1:
            raise serializers.ValidationError("Provide either format or bates_pages.")
        return attrs


@api_view(["PATCH", "DELETE"])
def edition_entry(request: Request, code: str, edition_id: int, entry_id: int) -> Response:
    """PATCH format or recorded Bates pages. DELETE: take the entry out of the draft."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    entry = get_object_or_404(ProductionEntry.objects.select_related("item", "version"), pk=entry_id, edition=edition)
    try:
        if request.method == "DELETE":
            services.remove_entry(edition, entry)
            return Response(status=204)
        form = EntryEditForm(data=request.data)
        form.is_valid(raise_exception=True)
        if "bates_pages" in form.validated_data:
            services.set_bates_pages(edition, entry, form.validated_data["bates_pages"])
        else:
            services.set_format(edition, form.validated_data["format"], entry=entry)
    except services.ProductionError as exc:
        return _error(exc)
    visible = set(scope.all_visible_versions(proceeding).filter(pk=entry.version_id).values_list("pk", flat=True))
    return Response(entry_dict(entry, visible))


@api_view(["GET", "POST"])
def edition_preflight(request: Request, code: str, edition_id: int) -> Response:
    """Run the checks now: blockers stop a freeze, warnings do not. Changes nothing."""
    proceeding = _proceeding(code)
    return Response(preflight.run(_edition(proceeding, edition_id), user=request.user))


@api_view(["POST"])
def edition_freeze(request: Request, code: str, edition_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    try:
        edition = services.freeze(edition, request.user)
    except services.ProductionError as exc:
        return _error(exc)
    return Response(edition_dict(edition, entries=True))


@api_view(["GET"])
def edition_manifest(request: Request, code: str, edition_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    if not edition.is_frozen:
        return Response({"detail": "Only a frozen edition has a manifest."}, status=404)
    return Response({"manifest_sha256": edition.manifest_sha256, "manifest": edition.manifest})


@api_view(["POST"])
def entry_make_pdf(request: Request, code: str, edition_id: int, entry_id: int) -> Response:
    """Ask for the missing PDF copy of a draft entry (the preflight's "make_pdf" action)."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    entry = get_object_or_404(ProductionEntry.objects.select_related("item", "version"), pk=entry_id, edition=edition)
    try:
        run = services.make_pdf(edition, entry)
    except services.ProductionError as exc:
        return _error(exc)
    return Response({"detail": "The PDF copy is being made. Check again when it is ready.",
                     "run": run.id, "status": run.status}, status=202)


def _download(result: export.ExportResult) -> HttpResponse:
    response = HttpResponse(result.content, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{result.filename}"'
    response["X-Pack-Manifest-Sha256"] = result.manifest_sha256
    return response


def _export_error(exc: services.ProductionError) -> Response:
    body = {"detail": str(exc)}
    if isinstance(exc, export.LeakFound):
        body["findings"] = [{k: f[k] for k in ("file", "kind", "message")} for f in exc.findings]
        return Response(body, status=409)
    if isinstance(exc, export.PolicyBlocked):
        body["blocked"] = exc.blocked
        return Response(body, status=403)
    return Response(body, status=400)


@api_view(["POST"])
def edition_export_folder(request: Request, code: str, edition_id: int):
    """The production folder (ZIP) for the other side: files named by production number, index.csv, index.pdf,
    production.json, manifest.json, verify_pack.py. Refused (409) if the leak check finds anything private."""
    edition = _edition(_proceeding(code), edition_id)
    try:
        return _download(export.build_folder(edition, request.user))
    except services.ProductionError as exc:
        return _export_error(exc)


@api_view(["POST"])
def edition_export_private_log(request: Request, code: str, edition_id: int):
    """The user's private log (ZIP, stamped PRIVATE): evidence label ↔ production number, with the reasons."""
    edition = _edition(_proceeding(code), edition_id)
    try:
        return _download(export.build_private_log(edition, request.user))
    except services.ProductionError as exc:
        return _export_error(exc)


# --------------------------------------------------------------- delivery


class DeliveryForm(serializers.Serializer):
    delivered_on = serializers.DateField()
    method = serializers.ChoiceField(ProductionDelivery.Method.choices)
    recipient = serializers.CharField(max_length=200)
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


@api_view(["GET", "POST"])
def edition_deliveries(request: Request, code: str, edition_id: int) -> Response:
    """GET: when, how and to whom the edition was sent. POST {delivered_on, method, recipient, note?}: "Record that I
    sent this" (frozen editions only). Records are never changed; a correction is another record."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    if request.method == "POST":
        form = DeliveryForm(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            row = services.record_delivery(edition, request.user, **form.validated_data)
        except services.ProductionError as exc:
            return _error(exc)
        return Response(delivery_dict(row), status=201)
    rows = edition.deliveries.select_related("recorded_by").order_by("delivered_on", "recorded_at", "id")
    return Response([delivery_dict(r) for r in rows])


# --------------------------------------------------------------- per item


@api_view(["GET"])
def item_status(request: Request, code: str, label: str) -> Response:
    """Derived production status of each version of an item in this case (text, never stored)."""
    proceeding = _proceeding(code)
    item = scope.item_or_404(proceeding, label)
    versions = services.item_status(proceeding, item)
    # For the inspector's "Confirm redacted version": whether the item is tagged and which versions are confirmed.
    confirmed = set(RedactionConfirmation.objects.filter(version__in=scope.visible_versions(proceeding, item))
                    .values_list("version__number", flat=True))
    copies = {v.number: v for v in scope.visible_versions(proceeding, item)}
    for row in versions:
        number = row["version"]
        copy = copies.get(number)
        generated = bool(copy and copy.requires_parent_access)
        row["redaction_confirmed"] = number in confirmed
        row["redaction_source_pdf"] = bool(copy and copy.kind == DocumentVersion.Kind.PDF)
        row["generated_redaction"] = generated
        row["redaction_shareable"] = generated and policy.decide(
            request.user, proceeding, version=copy, destination=policy.EXPORT_SHARED,
        ).allowed
    return Response({"label": item.label, "versions": versions,
                     "needs_redaction": services.needs_redaction(proceeding, item)})


class RedactionForm(serializers.Serializer):
    authorize_sharing = serializers.BooleanField(default=False)
    version = serializers.IntegerField(min_value=1)
    confirmed = serializers.BooleanField()
    note = serializers.CharField(required=False, allow_blank=True, default="")


def _confirmation_dict(row: RedactionConfirmation) -> dict:
    return {"id": row.id, "version": row.version.number, "note": row.note,
            "confirmed_by": row.confirmed_by.get_username(), "confirmed_at": row.confirmed_at}


@api_view(["GET", "POST"])
def redaction_confirmations(request: Request, code: str, label: str) -> Response:
    """GET: confirmations for the item's versions. POST {version, confirmed: true, note?}: "This version is a
    redacted copy and I checked it." Only an explicit tick counts; the row can never be changed."""
    proceeding = _proceeding(code)
    item = scope.item_or_404(proceeding, label)
    if request.method == "POST":
        form = RedactionForm(data=request.data)
        form.is_valid(raise_exception=True)
        if not form.validated_data["confirmed"]:
            return Response({"detail": "Tick “I checked this redaction” to confirm it."}, status=400)
        version = scope.version_or_404(proceeding, item.label, form.validated_data["version"])
        try:
            with transaction.atomic():
                if form.validated_data["authorize_sharing"]:
                    redaction.authorize_sharing(request.user, proceeding, version)
                row = services.confirm_redaction(
                    version, request.user, form.validated_data["note"], proceeding=proceeding,
                )
        except services.ProductionError as exc:
            return _error(exc)
        return Response(_confirmation_dict(row), status=201)
    versions = scope.visible_versions(proceeding, item)
    rows = (RedactionConfirmation.objects.filter(version__in=versions)
            .select_related("version", "confirmed_by").order_by("version__number", "confirmed_at", "id"))
    return Response([_confirmation_dict(r) for r in rows])
