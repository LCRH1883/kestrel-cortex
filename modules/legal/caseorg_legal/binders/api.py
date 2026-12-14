"""Binder desk API: aliases, binders, editions, leaf mapping, freeze, index and paper lookup.

Every route takes the proceeding code from the URL. Binder and edition IDs are
looked up inside that proceeding, so a guessed ID from another case is a 404.
Evidence references go through documents.scope.
"""

from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import export as pack_export
from . import services
from .models import Audience, Binder, BinderEdition, BinderLeaf, CaseAlias, CourtExhibit, RecordProfile


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _edition(proceeding: Proceeding, edition_id: int) -> BinderEdition:
    return get_object_or_404(
        BinderEdition.objects.select_related("binder__proceeding", "frozen_by"),
        pk=edition_id, binder__proceeding=proceeding,
    )


def _error(exc: Exception) -> Response:
    status = 409 if isinstance(exc, services.FrozenEditionError) else 400
    return Response({"detail": str(exc)}, status=status)


def edition_dict(edition: BinderEdition, *, leaves: bool = False, proceeding=None) -> dict:
    stats = edition.leaves.all()
    out = {
        "id": edition.id,
        "binder_id": edition.binder_id,
        "number": edition.number,
        "status": edition.status,
        "frozen": edition.is_frozen,
        "frozen_at": edition.frozen_at,
        "frozen_by": edition.frozen_by.get_username() if edition.frozen_by else None,
        "manifest_sha256": edition.manifest_sha256,
        "print_settings": edition.print_settings,
        "leaf_count": stats.count(),
        "volumes": sorted(set(stats.values_list("volume", flat=True))),
        "created_at": edition.created_at,
    }
    if leaves:
        out["leaves"] = services.index_rows(proceeding or edition.binder.proceeding, edition)
    return out


def binder_dict(binder: Binder) -> dict:
    return {
        "id": binder.id,
        "title": binder.title,
        "purpose": binder.purpose,
        "hearing": binder.hearing,
        "audience": binder.audience,
        "audience_label": binder.get_audience_display(),
        "record_profile": binder.record_profile,
        "record_profile_label": binder.get_record_profile_display(),
        "profile_guidance": services.profile_guidance(binder.record_profile),
        "editions": [edition_dict(e) for e in binder.editions.select_related("frozen_by").order_by("number")],
    }


# ------------------------------------------------------------------ binders


class BinderForm(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    purpose = serializers.CharField(required=False, allow_blank=True, default="")
    hearing = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    audience = serializers.ChoiceField(Audience.choices, required=False)
    record_profile = serializers.ChoiceField(
        RecordProfile.choices, required=False, default=RecordProfile.PRIVATE_PREP
    )


@api_view(["GET", "POST"])
def binders(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "POST":
        form = BinderForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = dict(form.validated_data)
        if "audience" not in data:
            data["audience"] = services.profile_guidance(data["record_profile"])["audience_default"]
        with transaction.atomic():
            binder = Binder.objects.create(proceeding=proceeding, created_by=request.user, **data)
            services.new_edition(binder)
        return Response(binder_dict(binder), status=201)
    return Response([binder_dict(b) for b in proceeding.binders.order_by("title", "id")])


class EditionForm(serializers.Serializer):
    copy_from = serializers.IntegerField(required=False, allow_null=True)
    print_settings = serializers.JSONField(required=False, default=dict)


@api_view(["POST"])
def binder_editions(request: Request, code: str, binder_id: int) -> Response:
    proceeding = _proceeding(code)
    binder = get_object_or_404(Binder, pk=binder_id, proceeding=proceeding)
    form = EditionForm(data=request.data)
    form.is_valid(raise_exception=True)
    copy_from = None
    if form.validated_data.get("copy_from"):
        copy_from = get_object_or_404(BinderEdition, pk=form.validated_data["copy_from"], binder=binder)
    try:
        edition = services.new_edition(
            binder, copy_from=copy_from, print_settings=form.validated_data.get("print_settings") or {}
        )
    except services.MappingError as exc:
        return _error(exc)
    return Response(edition_dict(edition), status=201)


@api_view(["GET"])
def edition_detail(request: Request, code: str, edition_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    out = edition_dict(edition, leaves=True, proceeding=proceeding)
    out["binder"] = {k: v for k, v in binder_dict(edition.binder).items() if k != "editions"}
    return Response(out)


# --------------------------------------------------------------- leaf mapping


class LeafForm(serializers.Serializer):
    volume = serializers.IntegerField(min_value=1)
    tab = serializers.CharField(max_length=20, allow_blank=True, required=False, default="")
    leaf_start = serializers.IntegerField(min_value=1)
    leaf_end = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    kind = serializers.ChoiceField(BinderLeaf.Kind.choices, required=False, default=BinderLeaf.Kind.SOURCE)
    label = serializers.CharField(max_length=40, required=False, allow_blank=True, default="",
                                  help_text="Evidence label or this proceeding's case label")
    version = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    page_start = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    printed_label = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    passage = serializers.BooleanField(required=False, default=False,
                                       help_text="Also record each source page as a passage placement")


def _item_for_label(proceeding, label: str):
    """Evidence label or case alias → visible item (404 if not visible here)."""
    alias = None
    key = services._key(label)
    for a in CaseAlias.objects.filter(proceeding=proceeding):
        if services._key(a.label) == key:
            alias = a
            break
    if alias is not None:
        return scope.item_or_404(proceeding, alias.evidence_item.label)
    return scope.item_or_404(proceeding, label.strip().upper())


@api_view(["POST"])
def edition_leaves(request: Request, code: str, edition_id: int) -> Response:
    """Map an already printed binder: one leaf or a range, source pages or cover/insert/blank sheets."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    form = LeafForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    version = None
    if d["kind"] == BinderLeaf.Kind.SOURCE:
        if not d["label"] or not d.get("page_start"):
            return Response({"detail": "A source leaf needs an evidence label and the first PDF page."}, status=400)
        item = _item_for_label(proceeding, d["label"])
        versions = scope.visible_versions(proceeding, item).order_by("number")
        version = versions.filter(number=d["version"]).first() if d.get("version") else versions.last()
        if version is None:
            return Response({"detail": f"{item.label} has no such version in {code}."}, status=400)
    try:
        with transaction.atomic():
            leaves = services.add_leaves(
                edition, volume=d["volume"], tab=d["tab"], leaf_start=d["leaf_start"], leaf_end=d.get("leaf_end"),
                kind=d["kind"], version=version, page_start=d.get("page_start"),
                printed_label=d["printed_label"], note=d["note"], proceeding=proceeding,
            )
            if d["passage"] and version is not None:
                for leaf in leaves:
                    services.add_placement(edition, leaf, version=version, page_start=leaf.source_page,
                                           proceeding=proceeding)
    except (services.MappingError, services.FrozenEditionError) as exc:
        return _error(exc)
    except IntegrityError:
        return Response({"detail": "Those leaves overlap an existing mapping."}, status=400)
    edition.refresh_from_db()
    return Response(edition_dict(edition, leaves=True, proceeding=proceeding), status=201)


class FamilyPlaceForm(serializers.Serializer):
    label = serializers.CharField(max_length=40)
    version = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    volume = serializers.IntegerField(min_value=1)
    tab = serializers.CharField(max_length=20, allow_blank=True, required=False, default="")
    leaf_start = serializers.IntegerField(min_value=1)
    include_attachments = serializers.BooleanField(required=False, default=True)
    skip_privileged = serializers.BooleanField(required=False, default=False)
    printed_label = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@api_view(["POST"])
def edition_place_family(request: Request, code: str, edition_id: int) -> Response:
    """Place an email's fixed PDF and (optionally) its visible attachments consecutively in a binder."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    form = FamilyPlaceForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _item_for_label(proceeding, d["label"])
    versions = scope.visible_versions(proceeding, item).order_by("number")
    version = versions.filter(number=d["version"]).first() if d.get("version") else versions.last()
    if version is None:
        return Response({"detail": f"{item.label} has no such version in {code}."}, status=400)
    try:
        summary = services.place_family(
            edition,
            proceeding=proceeding,
            parent_version=version,
            volume=d["volume"],
            tab=d["tab"],
            leaf_start=d["leaf_start"],
            include_attachments=d["include_attachments"],
            skip_privileged=d["skip_privileged"],
            printed_label=d["printed_label"],
            note=d["note"],
        )
    except (services.MappingError, services.FrozenEditionError) as exc:
        return _error(exc)
    except IntegrityError:
        return Response({"detail": "Those leaves overlap an existing mapping."}, status=400)
    edition.refresh_from_db()
    return Response({**summary, "edition": edition_dict(edition, leaves=True, proceeding=proceeding)}, status=201)


@api_view(["DELETE"])
def edition_leaf_delete(request: Request, code: str, edition_id: int, leaf_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    leaf = get_object_or_404(BinderLeaf, pk=leaf_id, edition=edition)
    try:
        services.delete_leaf(edition, leaf)
    except (services.MappingError, services.FrozenEditionError) as exc:
        return _error(exc)
    return Response(edition_dict(edition, leaves=True, proceeding=proceeding))


@api_view(["POST"])
def edition_freeze(request: Request, code: str, edition_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    try:
        edition = services.freeze(edition, request.user)
    except (services.MappingError, services.FrozenEditionError) as exc:
        return _error(exc)
    return Response(edition_dict(edition))


@api_view(["GET"])
def edition_manifest(request: Request, code: str, edition_id: int) -> Response:
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    if not edition.is_frozen:
        return Response({"detail": "Only a frozen edition has a manifest."}, status=404)
    return Response({"manifest_sha256": edition.manifest_sha256, "manifest": edition.manifest})


@api_view(["GET"])
def edition_index(request: Request, code: str, edition_id: int) -> Response:
    """Printable private index of one edition."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    binder = edition.binder
    return Response({
        "proceeding": {"code": proceeding.code, "title": proceeding.title,
                       "court_file_number": proceeding.court_file_number},
        "binder": {"id": binder.id, "title": binder.title, "purpose": binder.purpose,
                   "hearing": binder.hearing, "audience": binder.audience,
                   "audience_label": binder.get_audience_display(),
                   "record_profile": binder.record_profile,
                   "record_profile_label": binder.get_record_profile_display(),
                   "profile_guidance": services.profile_guidance(binder.record_profile)},
        "edition": {"id": edition.id, "number": edition.number, "status": edition.status,
                    "frozen_at": edition.frozen_at, "manifest_sha256": edition.manifest_sha256},
        "rows": services.index_rows(proceeding, edition),
    })


class ExportPackForm(serializers.Serializer):
    audience = serializers.ChoiceField(Audience.choices, required=False, default=Audience.PRIVATE)


@api_view(["POST"])
def edition_export(request: Request, code: str, edition_id: int) -> Response | HttpResponse:
    """Export a frozen edition as a verifiable, disconnected hearing pack ZIP."""
    proceeding = _proceeding(code)
    edition = _edition(proceeding, edition_id)
    form = ExportPackForm(data=request.data)
    form.is_valid(raise_exception=True)
    audience = form.validated_data["audience"]
    # Optional: frozen analysis exports (GraphSnapshot ids or EX ids) to carry under analysis/<EX id>/.
    analysis_snapshots = request.data.get("analysis_snapshots") if hasattr(request.data, "get") else None
    try:
        result = pack_export.build_hearing_pack(
            edition, request.user, audience=audience, analysis_snapshots=analysis_snapshots
        )
    except pack_export.ExportValidationError as exc:
        return Response({"detail": str(exc)}, status=400)
    except pack_export.ExportPolicyError as exc:
        return Response({"detail": exc.detail, "blocked_items": exc.blocked_items}, status=403)

    response = HttpResponse(result.content, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{result.filename}"'
    response["X-Pack-Manifest-Sha256"] = result.manifest_sha256
    return response


# -------------------------------------------------------------- lookups


@api_view(["GET"])
def resolve(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    return Response(services.resolve(proceeding, request.query_params.get("q", "")))


@api_view(["GET"])
def binder_locations(request: Request, code: str) -> Response:
    """For the reader header: this proceeding's aliases and binder placements of a version/page."""
    proceeding = _proceeding(code)
    label = request.query_params.get("label", "")
    item = scope.item_or_404(proceeding, label)
    v = request.query_params.get("v")
    page = request.query_params.get("page")
    try:
        page_no = int(page) if page else None
        v_no = int(v) if v else None
    except ValueError:
        return Response({"detail": "v and page must be numbers."}, status=400)
    if v_no is not None:
        versions = [scope.version_or_404(proceeding, item.label, v_no)]
    else:
        versions = list(scope.visible_versions(proceeding, item).order_by("number"))
    placements = []
    for version in versions:
        for row in services.placements_for(proceeding, version, page_no):
            row["interpretation"] = services.PDF_PAGE
            placements.append(row)
    exhibits = [
        {"designation": ex.designation, "hearing": ex.hearing, "status": ex.status,
         "version": ex.version.number if ex.version else None}
        for ex in CourtExhibit.objects.filter(proceeding=proceeding, evidence_item=item).select_related("version")
    ]
    return Response({
        "label": item.label,
        "version": v_no,
        "page": page_no,
        "aliases": services.aliases_for(proceeding, item),
        "placements": placements,
        "exhibits": exhibits,
    })


# ------------------------------------------------------------------ aliases


class AliasForm(serializers.Serializer):
    label = serializers.CharField(max_length=40)
    evidence_label = serializers.CharField(max_length=30)
    namespace = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    issuer = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")


def _alias_row(alias: CaseAlias) -> dict:
    return {**services.alias_dict(alias), "evidence_label": alias.evidence_item.label,
            "evidence_title": alias.evidence_item.title}


@api_view(["GET", "POST"])
def aliases(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "POST":
        form = AliasForm(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        item = scope.item_or_404(proceeding, d["evidence_label"].strip().upper())
        try:
            alias = services.create_alias(proceeding, item, label=d["label"], namespace=d["namespace"],
                                          issuer=d["issuer"], notes=d["notes"])
        except services.MappingError as exc:
            return _error(exc)
        except IntegrityError:
            return Response({"detail": "That label is already used in this proceeding."}, status=400)
        return Response(_alias_row(alias), status=201)
    visible = scope.visible_items(proceeding)
    rows = CaseAlias.objects.filter(proceeding=proceeding, evidence_item__in=visible).select_related("evidence_item")
    if request.query_params.get("item"):
        rows = rows.filter(evidence_item__label=request.query_params["item"])
    return Response([_alias_row(a) for a in rows.order_by("label")])


@api_view(["DELETE"])
def alias_delete(request: Request, code: str, alias_id: int) -> Response:
    proceeding = _proceeding(code)
    alias = get_object_or_404(CaseAlias, pk=alias_id, proceeding=proceeding,
                              evidence_item__in=scope.visible_items(proceeding))
    alias.delete()
    return Response(status=204)


# ---------------------------------------------------------- court exhibits


class ExhibitForm(serializers.Serializer):
    designation = serializers.CharField(max_length=40)
    evidence_label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    hearing = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(CourtExhibit.Status.choices, required=False, default=CourtExhibit.Status.PROPOSED)
    date = serializers.DateField(required=False, allow_null=True)


def _exhibit_row(ex: CourtExhibit) -> dict:
    return {"id": ex.id, "designation": ex.designation, "hearing": ex.hearing, "status": ex.status,
            "date": ex.date, "evidence_label": ex.evidence_item.label,
            "version": ex.version.number if ex.version else None}


@api_view(["GET", "POST"])
def exhibits(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "POST":
        form = ExhibitForm(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        item = scope.item_or_404(proceeding, d["evidence_label"].strip().upper())
        version = scope.version_or_404(proceeding, item.label, d["version"]) if d.get("version") else None
        checked = [version] if version else list(scope.visible_versions(proceeding, item))
        for v in checked:
            problem = services.court_privilege_problem(proceeding, v)
            if problem:
                return Response({"detail": problem}, status=400)
        try:
            ex = CourtExhibit.objects.create(
                proceeding=proceeding, evidence_item=item, version=version, designation=d["designation"].strip(),
                hearing=d["hearing"].strip(), status=d["status"], date=d.get("date"),
            )
        except IntegrityError:
            return Response({"detail": "That exhibit number is already used for this hearing."}, status=400)
        return Response(_exhibit_row(ex), status=201)
    rows = CourtExhibit.objects.filter(
        proceeding=proceeding, evidence_item__in=scope.visible_items(proceeding)
    ).select_related("evidence_item", "version")
    return Response([_exhibit_row(ex) for ex in rows])
