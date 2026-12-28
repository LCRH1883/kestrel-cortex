"""REST API for correcting a registered pleading's paragraphs by hand (see paragraph_edit).

Every change can be sent with `"dry_run": true` first: the reply lists the label changes it would
make (and how many of those paragraphs carry allegation links or responses) without saving anything.
"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import paragraph_edit, services
from .models import ParagraphAnchor
from .visibility import visible_family_versions


def _dry_run(request: Request) -> bool:
    raw = request.data.get("dry_run") if hasattr(request.data, "get") else None
    raw = raw if raw is not None else request.query_params.get("dry_run")
    return raw in (True, "1", "true", "yes")


def linked_count(changes: list[dict]) -> int:
    ids = [c["id"] for c in changes]
    return (
        ParagraphAnchor.objects.filter(id__in=ids)
        .filter(Q(claim_links__isnull=False) | Q(response_matches__isnull=False))
        .distinct()
        .count()
    )


def respond(request: Request, proceeding, family_id: int, version_id: int, run, status: int = 200) -> Response:
    """Run a change (or its dry run) and reply with the label changes, plus the updated list when saved."""
    dry_run = _dry_run(request)
    try:
        changes = run(dry_run)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    if dry_run:
        return Response({"dry_run": True, "changes": changes, "linked": linked_count(changes)})
    body = services.list_version_paragraphs(proceeding, family_id, version_id)
    return Response({**body, "changes": changes}, status=status)


def _edit(request, proceeding, family_id, version_id, change):
    return lambda dry_run: paragraph_edit.run(
        proceeding, family_id, version_id, request.user, change, dry_run=dry_run
    )


@api_view(["PATCH", "DELETE"])
def paragraph_detail(request: Request, code: str, family_id: int, version_id: int, paragraph_id: int) -> Response:
    """PATCH: kind, part (+ `following`), level / `level_delta`, label ("" = number automatically),
    page (null = back to the PDF page), corrected_text, left_out, strike {start, end, struck} (strike
    out or un-strike text by hand), marks null (back to the PDF's marks). DELETE: links move to the paragraph above."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if request.method == "PATCH" else {}

    def change(edit):
        p = edit.get(paragraph_id)
        if request.method == "DELETE":
            edit.delete(p)
            return
        if "kind" in data:
            edit.set_kind(p, data["kind"])
        if "part" in data:
            edit.set_part(p, data["part"] or "", following=bool(data.get("following")))
        if "level_delta" in data:
            edit.set_level(p, p.level + int(data["level_delta"]))
        elif "level" in data:
            edit.set_level(p, int(data["level"]))
        if "label" in data:
            edit.set_label(p, data["label"])
        if "page" in data:
            page = data["page"]
            edit.set_page(p, int(page) if page not in (None, "") else None)
        if "corrected_text" in data:
            p.corrected_text = (data["corrected_text"] or "").strip()
        if "left_out" in data:
            edit.set_left_out(p, data["left_out"] is True)
        if "strike" in data:
            strike = data["strike"] if isinstance(data["strike"], dict) else {}
            try:
                start, end = int(strike["start"]), int(strike["end"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("Select the words to strike out.") from None
            edit.set_struck(p, start, end, strike.get("struck") is not False)
        if "marks" in data and data["marks"] is None:
            edit.reset_marks(p)

    return respond(request, proceeding, family_id, version_id, _edit(request, proceeding, family_id, version_id, change))


@api_view(["POST"])
def paragraph_split(request: Request, code: str, family_id: int, version_id: int, paragraph_id: int) -> Response:
    """Split at `offsets` (code-point positions in the paragraph text); 2 offsets make the middle its own paragraph."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        offsets = [int(o) for o in request.data.get("offsets") or []]
    except (TypeError, ValueError):
        return Response({"detail": "offsets must be whole numbers."}, status=400)

    def change(edit):
        edit.split(edit.get(paragraph_id), offsets)

    return respond(
        request, proceeding, family_id, version_id, _edit(request, proceeding, family_id, version_id, change), 201
    )


@api_view(["POST"])
def paragraph_merge(request: Request, code: str, family_id: int, version_id: int, paragraph_id: int) -> Response:
    """Merge with the `previous` or `next` paragraph; links of the one removed move to the one kept."""
    proceeding = get_object_or_404(Proceeding, code=code)
    direction = request.data.get("with")
    if direction not in ("previous", "next"):
        return Response({"detail": 'Say "previous" or "next".'}, status=400)

    def change(edit):
        edit.merge(edit.get(paragraph_id), direction)

    return respond(request, proceeding, family_id, version_id, _edit(request, proceeding, family_id, version_id, change))


@api_view(["POST"])
def paragraph_move(request: Request, code: str, family_id: int, version_id: int, paragraph_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    direction = request.data.get("direction")
    if direction not in ("up", "down"):
        return Response({"detail": 'Say "up" or "down".'}, status=400)

    def change(edit):
        edit.move(edit.get(paragraph_id), direction)

    return respond(request, proceeding, family_id, version_id, _edit(request, proceeding, family_id, version_id, change))


@api_view(["PUT"])
def paragraph_styles(request: Request, code: str, family_id: int, version_id: int) -> Response:
    """Numbering style of one Part: {part, main, sub, subsub, restart}. Renumbers that Part."""
    proceeding = get_object_or_404(Proceeding, code=code)
    part = request.data.get("part") or ""

    def change(edit):
        edit.set_style(part, dict(request.data))

    return respond(request, proceeding, family_id, version_id, _edit(request, proceeding, family_id, version_id, change))


@api_view(["GET"])
def pleading_versions_for_source(request: Request, code: str) -> Response:
    """The pleading versions whose file is evidence `?label=` version `?version=`, so the reader can
    offer "Add as pleading paragraph" on a selection. Newest pleading first."""
    proceeding = get_object_or_404(Proceeding, code=code)
    label = (request.query_params.get("label") or "").strip()
    try:
        number = int(request.query_params.get("version") or 0)
    except ValueError:
        number = 0
    if not label or number < 1:
        return Response({"detail": "label and version are required."}, status=400)
    from caseorg_core.documents import numbering, scope

    # An old label (EV- before it became CD-) still works, and so does an item still shared with this case.
    item = numbering.resolve(label, proceeding=proceeding) or scope.find_item(proceeding, label)
    if item is None:
        return Response([])
    rows = (
        visible_family_versions(proceeding).filter(
            document_version__evidence_item=item,
            document_version__number=number,
        )
        .filter(Q(family__doc_type__is_pleading=True) | Q(family__home_class=1))
        .select_related("family")
        .order_by("-family_id", "-version_number")
    )
    return Response(
        [
            {
                "family_id": r.family_id,
                "version_id": r.id,
                "version_number": r.version_number,
                "display_label": r.family.display_label,
            }
            for r in rows
        ]
    )
