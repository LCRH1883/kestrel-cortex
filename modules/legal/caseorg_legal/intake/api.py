"""Pleadings in a case: our drafts, suggestions from a registered pleading,
the answers a response is built from, rebuilding and recording the filing."""

from collections import Counter
from datetime import date

from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import kept_roles
from caseorg_core.documents import scope
from caseorg_legal.register.models import DocumentFamily, ParagraphAnchor
from caseorg_legal.register.visibility import current_pleading_versions, permitted_pleading_paragraphs

from . import additional_claims, local_confirm, local_suggest, response, services, suggest
from .models import PleadingDraft


def _draft(code: str, draft_id: int) -> PleadingDraft:
    return get_object_or_404(
        PleadingDraft.objects.select_related("proceeding", "family", "document__head"), proceeding__code=code, id=draft_id
    )


@api_view(["GET", "POST"])
def pleading_drafts(request: Request, code: str) -> Response:
    """List the case's pleading drafts or start one from its current records."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        data = request.data
        if not isinstance(data, dict):
            return Response({"detail": "Send a pleading draft request as an object."}, status=400)
        form = data.get("form", PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM)
        if form == PleadingDraft.Form.RESPONSE:
            return _start_response(request, proceeding)
        if isinstance(form, str) and form in additional_claims.FORMS:
            return _start_additional_claim(request, proceeding, form)
        if form != PleadingDraft.Form.NOTICE_OF_CIVIL_CLAIM:
            return Response({"detail": "Choose a supported pleading form."}, status=400)
        existing = services.open_draft(proceeding)
        if existing is not None:
            return Response(
                {"detail": "This case already has a Notice of Civil Claim draft.", "draft_id": existing.id}, status=409
            )
        try:
            draft = services.create_draft(proceeding, request.user)
        except (services.IntakeError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(services.draft_payload(draft), status=201)
    drafts = PleadingDraft.objects.filter(proceeding=proceeding).select_related(
        "family__doc_type", "family__related_family", "document__head", "filed_version", "answers"
    )
    return Response([services.draft_payload(d) for d in drafts])


@api_view(["POST"])
def pleading_draft_rebuild(request: Request, code: str, draft_id: int) -> Response:
    draft = _draft(code, draft_id)
    try:
        services.rebuild(draft, request.user)
    except services.IntakeError as exc:
        return Response({"detail": str(exc)}, status=409)
    draft.document.refresh_from_db()
    return Response(services.draft_payload(draft))


@api_view(["POST"])
def pleading_draft_file(request: Request, code: str, draft_id: int) -> Response:
    """POST {court_file_number, filed_on, registry?, evidence_label?, evidence_version?, named_party_ids?}."""
    draft = _draft(code, draft_id)
    data = request.data if isinstance(request.data, dict) else {}
    number = data.get("court_file_number")
    if not isinstance(number, str) or len(number.strip()) > 60:
        return Response({"detail": "Enter the court file number (at most 60 characters)."}, status=400)
    try:
        filed_on = date.fromisoformat(str(data.get("filed_on") or ""))
    except ValueError:
        return Response({"detail": "Enter the filed date, e.g. 2026-12-07."}, status=400)
    registry = data.get("registry") or ""
    label = data.get("evidence_label") or ""
    if not isinstance(registry, str) or len(registry) > 60 or not isinstance(label, str):
        return Response({"detail": "Check the registry and the stamped copy."}, status=400)
    version = data.get("evidence_version")
    if version is not None and (not isinstance(version, int) or isinstance(version, bool)):
        return Response({"detail": "evidence_version must be a number."}, status=400)
    named = data.get("named_party_ids")
    if named is not None and (not isinstance(named, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in named)):
        return Response({"detail": "named_party_ids must be a list of IDs."}, status=400)
    try:
        services.record_filing(
            draft,
            request.user,
            file_number=number,
            filed_on=filed_on,
            registry=registry,
            evidence_label=label.strip(),
            evidence_version=version,
            named_party_ids=named,
        )
    except Http404:
        return Response({"detail": "That stamped copy isn't in this case's evidence."}, status=400)
    except services.IntakeError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.draft_payload(_draft(code, draft_id)))


def _start_response(request: Request, proceeding: Proceeding) -> Response:
    """POST {form: "response", answers_family_id, party_ids}: a response draft to a pleading served on us."""
    data = request.data
    family = _visible_family(proceeding, data.get("answers_family_id"))
    if family is None:
        return Response({"detail": "Choose a pleading in this case to answer."}, status=400)
    existing = response.open_response(family)
    if existing is not None:
        return Response({"detail": "This pleading already has a response draft.", "draft_id": existing.id}, status=409)
    try:
        draft = response.create_response(proceeding, family, request.user, data.get("party_ids"))
    except (response.ResponseError, ValueError) as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.draft_payload(draft), status=201)


def _start_additional_claim(request: Request, proceeding: Proceeding, form: str) -> Response:
    data = request.data
    parent_id = data.get("related_family_id")
    parent = None
    if parent_id is not None:
        parent = _visible_family(proceeding, parent_id)
        if parent is None or parent.doc_type.code != "nocc":
            return Response({"detail": "Choose a notice of civil claim in this case."}, status=400)
    try:
        draft = services.create_additional_claim(
            proceeding,
            request.user,
            form=form,
            filer_ids=data.get("party_ids"),
            recipient_ids=data.get("recipient_ids"),
            related_family=parent,
        )
    except services.IntakeConflict as exc:
        return Response({"detail": str(exc), "draft_id": exc.draft_id}, status=409)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.draft_payload(draft), status=201)


def _visible_family(proceeding: Proceeding, family_id) -> DocumentFamily | None:
    """A register entry of this case whose file (if any) the case may see; paper-only entries count."""
    if not isinstance(family_id, int) or isinstance(family_id, bool):
        return None
    family = (
        DocumentFamily.objects.filter(proceeding=proceeding, id=family_id)
        .select_related("doc_type", "party__party")
        .first()
    )
    if family is None:
        return None
    files = list(family.versions.filter(document_version__isnull=False).values_list("document_version__evidence_item_id", flat=True))
    if files and not scope.visible_items(proceeding).filter(id__in=files).exists():
        return None
    return family


@api_view(["GET"])
def pleadings(request: Request, code: str) -> Response:
    """Registered pleadings other than our own drafts, with what can be done next (suggestions, answer)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    visible = set(scope.visible_items(proceeding).values_list("id", flat=True))
    families = (
        DocumentFamily.objects.filter(proceeding=proceeding, doc_type__is_pleading=True, pleading_draft__isnull=True)
        .select_related("doc_type", "party__party")
        .prefetch_related("versions__document_version", "response_drafts")
        .order_by("id")
    )
    active = current_pleading_versions(proceeding)
    available = set(active.values_list("family_id", flat=True))
    rows = permitted_pleading_paragraphs(proceeding, active).filter(
        kind=ParagraphAnchor.Kind.PARAGRAPH, left_out=False,
    ).only("text", "corrected_text", "marks", "family_version__family_id").select_related("family_version")
    counts = Counter(row.family_version.family_id for row in rows.iterator() if row.effective_text.strip())
    out = []
    kept = kept_roles(f.party for f in families)
    for f in families:
        party = kept.get(f.party_id, f.party)
        versions = list(f.versions.all())
        files = [v for v in versions if v.document_version_id]
        if files and not any(v.document_version.evidence_item_id in visible for v in files):
            continue
        current = next((v for v in versions if v.is_current), versions[-1] if versions else None)
        drafts = sorted(f.response_drafts.all(), key=lambda d: d.id)
        out.append({
            "id": f.id,
            "label": f.display_label,
            "type": f.doc_type.name,
            "type_code": f.doc_type.code,
            "filed_by": f.filed_by,
            "party": {"id": party.id, "name": party.party.name, "side": party.side} if party else None,
            "date": current.meaningful_date if current else None,
            "date_kind": current.get_date_kind_display() if current else "",
            "has_file": bool(files),
            "paragraphs": counts[f.id],
            "can_answer": f.id in available and response.can_answer(f),
            "responses": [{"draft_id": d.id, "filed": d.filed_version_id is not None} for d in drafts],
        })
    return Response(out)


@api_view(["GET"])
def pleading_suggestions(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = _visible_family(proceeding, family_id)
    if family is None:
        raise Http404("No such pleading in this case.")
    return Response(suggest.suggestions(proceeding, family))


@api_view(["POST"])
def local_pleading_suggestions(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = _visible_family(proceeding, family_id)
    if family is None or not family.doc_type.is_pleading:
        raise Http404("No such pleading in this case.")
    data = request.data if isinstance(request.data, dict) else {}
    try:
        return Response(local_suggest.generate(
            request.user, proceeding, family, profile_id=data.get("profile_id"),
            version_id=data.get("version_id"), consent=data.get("consent"),
        ))
    except local_suggest.SuggestionError as exc:
        return Response({"detail": str(exc)}, status=exc.status)


@api_view(["POST"])
def confirm_local_pleading_suggestion(request: Request, code: str, family_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    family = _visible_family(proceeding, family_id)
    if family is None or not family.doc_type.is_pleading:
        raise Http404("No such pleading in this case.")
    data = request.data if isinstance(request.data, dict) else {}
    try:
        return Response(local_confirm.confirm(
            request.user, proceeding, family, token=data.get("token"), side=data.get("side"),
        ))
    except local_suggest.SuggestionError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    except IntegrityError:
        return Response({"detail": "The case changed while recording this suggestion. Review it and try again."}, status=409)


def _response_draft(code: str, draft_id: int) -> PleadingDraft:
    draft = _draft(code, draft_id)
    if draft.form != PleadingDraft.Form.RESPONSE or not draft.answers_id:
        raise Http404("Not a response draft.")
    return draft


@api_view(["GET"])
def pleading_draft_answers(request: Request, code: str, draft_id: int) -> Response:
    return Response(response.answers_payload(_response_draft(code, draft_id)))


@api_view(["PUT"])
def pleading_draft_answer_paragraphs(request: Request, code: str, draft_id: int) -> Response:
    """PUT {paragraph_ids, stance: admits | denies | no_knowledge | ""}; "" clears the answer."""
    draft = _response_draft(code, draft_id)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        response.set_paragraph_stance(draft, data.get("paragraph_ids"), data.get("stance", None) or "", request.user)
    except (response.ResponseError, ValueError) as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(response.answers_payload(draft))


@api_view(["PUT"])
def pleading_draft_answer_relief(request: Request, code: str, draft_id: int) -> Response:
    """PUT {relief_id, stance: consents | opposes | no_position | ""}."""
    draft = _response_draft(code, draft_id)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        response.set_relief_stance(draft, data.get("relief_id"), data.get("stance", None) or "")
    except response.ResponseError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(response.answers_payload(draft))


@api_view(["POST"])
def pleading_draft_relief_from_paragraphs(request: Request, code: str, draft_id: int) -> Response:
    """POST {paragraph_ids}: record the served pleading's relief paragraphs as relief items."""
    draft = _response_draft(code, draft_id)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        response.relief_from_paragraphs(draft, data.get("paragraph_ids"))
    except response.ResponseError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(response.answers_payload(draft))
