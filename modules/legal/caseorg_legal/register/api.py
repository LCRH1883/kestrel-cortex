"""REST API for the Case Document Register, Court Process Timeline, and Pleading Worksheet."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import PartyGroup, Proceeding, ProceedingParty

from . import amendment_carry, filers, paragraph_detect, reconstruction, services, version_edit
from .models import DocumentFamily
from .visibility import visible_family_versions


def _filter_ids(request, name):
    return tuple(int(raw) for raw in request.query_params.getlist(name) if raw.isascii() and raw.isdigit())


@api_view(["GET", "POST"])
def document_types(request: Request) -> Response:
    if request.method == "POST":
        try:
            created = services.create_document_type(request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(created, status=201)
    q = request.query_params.get("q", "")
    return Response(services.list_document_types(q=q))


@api_view(["GET", "POST"])
def register_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            family = services.create_family(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(services.get_family_detail(proceeding, family.id), status=201)

    # Pick up new legacy pleadings and amendments since the previous visit.
    if request.query_params.get("auto_sync", "1") == "1":
        services.sync_existing_pleadings(proceeding, request.user)

    raw_class = request.query_params.get("class")
    home_class = int(raw_class) if raw_class and raw_class.isdigit() else None
    raw_as_of = request.query_params.get("as_of", "").strip()
    try:
        as_of = services._parse_date(raw_as_of) if raw_as_of else None
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)

    return Response(
        services.list_register(
            proceeding,
            shortcut=request.query_params.get("shortcut", ""),
            home_class=home_class,
            party_ids=_filter_ids(request, "party"),
            group_ids=_filter_ids(request, "party_group"),
            q=request.query_params.get("q", ""),
            show_history=request.query_params.get("show_history", "1") in ("1", "true", "yes"),
            as_of=as_of,
        )
    )


@api_view(["POST"])
def register_sync_pleadings(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    created = services.sync_existing_pleadings(proceeding, request.user)
    return Response({"synced": created})


@api_view(["GET", "PATCH"])
@transaction.atomic
def register_detail(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "PATCH":
        family = get_object_or_404(DocumentFamily.objects.select_for_update(), proceeding=proceeding, id=family_id)
        data = request.data
        selection = None
        if "party_ids" in data or "group_ids" in data:
            try:
                selection = filers.resolve(proceeding, data)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)
        changed = []
        for field in ("display_label", "official_title", "form_number_override", "branch", "notes"):
            if field in data and isinstance(data[field], str):
                setattr(family, field, data[field].strip())
                changed.append(field)
        if "is_paper_only" in data:
            family.is_paper_only = bool(data["is_paper_only"])
            changed.append("is_paper_only")
        if selection is None and "party_id" in data:
            pid = data["party_id"]
            party = None
            if pid is not None:
                party = ProceedingParty.objects.filter(proceeding=proceeding, id=pid).first() if isinstance(pid, int) else None
                if party is None:
                    return Response({"detail": "That party isn't in this case."}, status=400)
            family.party = party
            if party is not None and "party_group_id" not in data:
                family.party_group = None
                changed.append("party_group")
            changed.append("party")
        if selection is None and "party_group_id" in data:
            gid = data["party_group_id"]
            group = None
            if gid is not None:
                group = PartyGroup.objects.filter(proceeding=proceeding, id=gid).first() if isinstance(gid, int) else None
                if group is None:
                    return Response({"detail": "That party group isn't in this case."}, status=400)
            family.party_group = group
            if group is not None and "party_id" not in data:
                family.party = None
                changed.append("party")
            changed.append("party_group")
        if "filed_by" in data:
            try:
                family.filed_by = services.filed_by_for(data["filed_by"])
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)
            changed.append("filed_by")
        if changed:
            family.save(update_fields=[*set(changed), "updated_at"])
        if selection is not None:
            filers.write(family, *selection)
        elif "party_id" in data or "party_group_id" in data:
            family.filer_links.all().delete()
        return Response(services.get_family_detail(proceeding, family.id))

    return Response(services.get_family_detail(proceeding, family_id))


@api_view(["POST"])
def register_add_version(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        services.add_family_version(proceeding, family_id, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.get_family_detail(proceeding, family_id), status=201)


@api_view(["PATCH"])
def register_version_detail(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """Correct one version's details (date, status, summary, received-in, file while no paragraphs are mapped)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        version_edit.update_family_version(proceeding, family_id, version_id, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.get_family_detail(proceeding, family_id))


@api_view(["PATCH", "DELETE"])
def register_event_detail(request: Request, code: str, family_id: int, event_id: int) -> Response:
    """Correct or remove a recorded event (filing, service…) of a document."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "DELETE":
            version_edit.delete_procedural_event(proceeding, family_id, event_id)
        else:
            version_edit.update_procedural_event(proceeding, family_id, event_id, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.get_family_detail(proceeding, family_id))


@api_view(["POST"])
def register_add_event(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        services.record_procedural_event(proceeding, request.user, request.data, family_id=family_id)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.get_family_detail(proceeding, family_id), status=201)


@api_view(["GET", "POST"])
def court_timeline_view(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            ev = services.record_procedural_event(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"id": ev.id, "title": ev.title}, status=201)

    if request.query_params.get("auto_sync", "1") == "1":
        services.sync_existing_pleadings(proceeding, request.user)

    raw_class = request.query_params.get("class")
    home_class = int(raw_class) if raw_class and raw_class.isdigit() else None
    return Response(
        services.court_timeline(
            proceeding,
            event_kind=request.query_params.get("kind", ""),
            home_class=home_class,
            party_ids=_filter_ids(request, "party"),
            group_ids=_filter_ids(request, "party_group"),
            claim_local_id=request.query_params.get("claim", ""),
            order_desc=request.query_params.get("order") == "desc",
        )
    )


@api_view(["GET", "POST"])
def version_paragraphs(request: Request, code: str, family_id: int, version_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        from .paragraph_api import respond

        return respond(
            request, proceeding, family_id, version_id,
            lambda dry_run: services.create_paragraph(
                proceeding, family_id, version_id, request.user, request.data, dry_run=dry_run
            ),
            status=201,
        )

    return Response(services.list_version_paragraphs(proceeding, family_id, version_id))


@api_view(["POST"])
def detect_version_paragraphs(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """Find numbered paragraphs in the version's stored text and add the missing ones."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        result = paragraph_detect.detect_and_store(proceeding, family_id, version_id, request.user)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(
        {**result, **services.list_version_paragraphs(proceeding, family_id, version_id)}, status=201
    )


@api_view(["POST"])
def suggest_version_matches_view(
    request: Request, code: str, family_id: int, version_id: int
) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = get_object_or_404(DocumentFamily, proceeding=proceeding, id=family_id)
    version = get_object_or_404(visible_family_versions(proceeding), family=family, id=version_id)
    return Response(services.suggest_version_matches(proceeding, family, version))


@api_view(["POST"])
def link_paragraphs_claim(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        result = services.link_paragraphs_to_claim(proceeding, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(result, status=201)


@api_view(["POST"])
def match_response_view(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        result = services.match_response_to_paragraphs(proceeding, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"matches": result}, status=201)


@api_view(["GET"])
def compare_versions(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = get_object_or_404(DocumentFamily, proceeding=proceeding, id=family_id)

    raw_from = request.query_params.get("from_version_id", "")
    raw_to = request.query_params.get("to_version_id", "")
    if not raw_from.isdigit() or not raw_to.isdigit():
        return Response({"detail": "from_version_id and to_version_id query parameters are required."}, status=400)

    versions = visible_family_versions(proceeding).filter(family=family)
    from_version = get_object_or_404(versions, id=int(raw_from))
    to_version = get_object_or_404(versions, id=int(raw_to))
    recompute = request.query_params.get("recompute") in ("1", "true", "yes")

    try:
        mappings = services.propose_paragraph_comparison(
            family, from_version, to_version, request.user, recompute=recompute
        )
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)

    return Response(services.serialize_comparison(proceeding, family, from_version, to_version, mappings, actor=request.user))


@api_view(["POST"])
def confirm_comparison(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = get_object_or_404(DocumentFamily, proceeding=proceeding, id=family_id)

    data = request.data or {}
    from_id = data.get("from_version_id")
    to_id = data.get("to_version_id")
    if not from_id or not to_id:
        return Response({"detail": "from_version_id and to_version_id are required."}, status=400)

    versions = visible_family_versions(proceeding).filter(family=family)
    from_version = get_object_or_404(versions, id=from_id)
    to_version = get_object_or_404(versions, id=to_id)
    mappings_data = data.get("mappings")
    if mappings_data is None:
        return Response({"detail": "mappings list is required."}, status=400)
    activate_version = bool(data.get("activate_version", False))

    try:
        mappings, created_items = services.confirm_paragraph_comparison(
            family,
            from_version,
            to_version,
            mappings_data,
            request.user,
            activate_version=activate_version,
        )
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)

    return Response(
        {
            "mappings": [services._serialize_mapping(m) for m in mappings],
            "created_review_items": [services._serialize_review_item(i) for i in created_items],
            "propagation": services.summarize_comparison_propagation(
                family, from_version, to_version, mappings, actor=request.user
            ),
            "family": services.get_family_detail(proceeding, family.id),
        }
    )


@api_view(["POST"])
def undo_comparison(request: Request, code: str, family_id: int) -> Response:
    """Take back a confirmed comparison while the new version is not current yet."""
    proceeding = get_object_or_404(Proceeding, code=code)
    family = get_object_or_404(DocumentFamily, proceeding=proceeding, id=family_id)
    data = request.data or {}
    versions = visible_family_versions(proceeding).filter(family=family)
    try:
        from_version = get_object_or_404(versions, id=int(data.get("from_version_id") or 0))
        to_version = get_object_or_404(versions, id=int(data.get("to_version_id") or 0))
        result = amendment_carry.undo(family, from_version, to_version, request.user)
    except (TypeError, ValueError) as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(result)


@api_view(["GET"])
def review_queue_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    status_param = request.query_params.get("status", "open").strip() or "open"
    category = request.query_params.get("category", "").strip()
    raw_fam = request.query_params.get("family_id", "").strip()
    family_id = int(raw_fam) if raw_fam.isdigit() else None

    return Response(
        services.list_review_queue(
            proceeding,
            status=status_param,
            category=category,
            family_id=family_id,
        )
    )


@api_view(["POST"])
def review_queue_resolve(request: Request, code: str, item_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = get_object_or_404(
        services.visible_review_queue(proceeding).select_related(
            "proceeding", "family", "from_version", "to_version", "mapping", "resolved_by"
        ),
        proceeding=proceeding,
        id=item_id,
    )
    data = request.data or {}
    new_status = (data.get("status") or "").strip()
    note = data.get("resolution_note") or ""
    try:
        services.resolve_review_item(item, new_status, note, request.user, relink=data.get("relink"))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    left = services._left_behind(proceeding, [item])
    return Response(services._serialize_review_item(item, left.get(item.id)))


@api_view(["GET"])
def review_queue_relink_options(request: Request, code: str, item_id: int) -> Response:
    """The links a document check can still move, and the paragraphs of the new version they can move to."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = get_object_or_404(
        services.visible_review_queue(proceeding).select_related("proceeding", "mapping__old_paragraph"), id=item_id
    )
    return Response(amendment_carry.relink_options(item))


@api_view(["GET"])
def register_as_of(request: Request, code: str) -> Response:
    """Read-only full historical register reconstruction as of an ISO date (?date=YYYY-MM-DD[&branch=<branch>])."""
    proceeding = get_object_or_404(Proceeding, code=code)
    raw_date = request.query_params.get("date")
    raw_branch = request.query_params.get("branch")
    try:
        as_of = reconstruction.parse_as_of_date(raw_date)
        branch = reconstruction.parse_branch(raw_branch)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(
        reconstruction.reconstruct_register_as_of(proceeding, as_of, actor=request.user, branch=branch)
    )


@api_view(["GET"])
def family_history(request: Request, code: str, family_id: int) -> Response:
    """What a document said then, and what became of each paragraph since (?paragraph= | ?version= | ?date=)."""
    from .pleading_history import pleading_history

    proceeding = get_object_or_404(Proceeding, code=code)
    params = request.query_params
    try:
        picked = {name: int(params[key]) for key, name in (("paragraph", "paragraph_id"), ("version", "version_id"))
                  if params.get(key)}
        if params.get("date"):
            picked["on"] = reconstruction.parse_as_of_date(params["date"])
    except ValueError:
        return Response({"detail": "Choose a version, a paragraph or a date (YYYY-MM-DD)."}, status=400)
    return Response(pleading_history(proceeding, family_id, **picked))


@api_view(["GET"])
def register_family_as_of(request: Request, code: str, family_id: int) -> Response:
    """Read-only single-family historical reconstruction as of an ISO date (?date=YYYY-MM-DD)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    raw_date = request.query_params.get("date")
    try:
        as_of = reconstruction.parse_as_of_date(raw_date)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(
        reconstruction.reconstruct_register_as_of(proceeding, as_of, actor=request.user, family_id=family_id)
    )
