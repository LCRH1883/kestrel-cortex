"""Service layer for applications, relief requests, hearings, determinations, and order terms."""

from datetime import date

from django.db import transaction
from django.db.models import Max, Prefetch
from django.utils import timezone

from caseorg_core.cases.groups import side_payload
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.parties import covered_by_links, replace_selection
from caseorg_core.cases.roles import kept_roles, own_first, show_kept, standing
from caseorg_legal.binders.models import BinderEdition
from caseorg_legal.court_calendar.times import occurrence
from caseorg_legal.register.models import DocumentFamilyVersion

from . import pinpoints, terms as order_terms
from .fields import choice, get_family, get_party, parse_day, parse_instant, party_name
from .models import (
    Application,
    ApplicationMaterial,
    ApplicationRespondent,
    ApplicationRequest,
    CourtDetermination,
    HearingOccurrence,
    OrderTerm,
    RequestResponsePosition,
)


def _ids(raw, name: str) -> list[int]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
        raise ValueError(f"{name} must be a list of IDs")
    return raw


def _sync_respondents(app: Application) -> None:
    """Keep ``respondents`` equal to every party the selection covers (groups expanded)."""
    app.respondents.set([c.party for c in covered_by_links(app.respondent_links.all(), as_recorded=True)])


def set_respondents(app: Application, party_ids, group_ids) -> None:
    """Who the application is against: parties on their own, or groups that follow their membership."""
    try:
        replace_selection(
            app.respondent_links.all(),
            lambda **target: ApplicationRespondent(application=app, **target),
            proceeding_id=app.proceeding_id,
            party_ids=_ids(party_ids, "respondent_ids"),
            group_ids=_ids(group_ids, "respondent_group_ids"),
        )
    except ValueError as exc:
        raise ValueError(str(exc)) from None
    _sync_respondents(app)


def refresh_respondents(proceeding_id: int) -> None:
    """After a party or group changes: re-expand the applications that chose a group."""
    for app in Application.objects.filter(proceeding_id=proceeding_id, respondent_links__group__isnull=False).distinct():
        _sync_respondents(app)


def _get_claim(proceeding: Proceeding, claim_id) -> ClaimIssue | None:
    if claim_id in (None, ""):
        return None
    claim = ClaimIssue.objects.filter(proceeding=proceeding, id=claim_id).first()
    if claim is None:
        raise ValueError(f"Claim {claim_id} does not belong to proceeding {proceeding.code}")
    return claim


def _get_binder_edition(proceeding: Proceeding, edition_id) -> BinderEdition | None:
    if edition_id in (None, ""):
        return None
    edition = BinderEdition.objects.filter(binder__proceeding=proceeding, id=edition_id).first()
    if edition is None:
        raise ValueError(f"BinderEdition {edition_id} does not belong to proceeding {proceeding.code}")
    return edition


def serialize_position(pos: RequestResponsePosition, kept: dict | None = None) -> dict:
    """``kept`` (``cases.roles.kept_roles``): the position stays with the role it was recorded for, under the kept name."""
    kept = kept_roles([pos.respondent]) if kept is None else kept
    return {
        "id": pos.id,
        "respondent_id": pos.respondent_id,
        "respondent_name": party_name(kept.get(pos.respondent_id, pos.respondent)),
        "stance": pos.stance,
        "stance_label": pos.get_stance_display(),
        "source_version_id": pos.source_version_id,
        "passage_ref": pos.passage_ref,
        "notes": pos.notes,
        "updated_at": pos.updated_at.isoformat(),
    }


def serialize_request(req: ApplicationRequest, kept: dict | None = None) -> dict:
    kept = kept_roles(p.respondent for p in req.positions.all()) if kept is None else kept
    return {
        "id": req.id,
        "order_index": req.order_index,
        "summary": req.summary,
        "exact_text": req.exact_text,
        "factual_basis": req.factual_basis,
        "legal_basis": req.legal_basis,
        "draft_order_terms": req.draft_order_terms,
        "speaking_notes": req.speaking_notes,
        "claim_id": req.claim_id,
        "claim_local_id": req.claim.local_id if req.claim else None,
        "disposition": req.disposition,
        "disposition_label": req.get_disposition_display(),
        "positions": [serialize_position(p, kept) for p in req.positions.all()],
        "created_at": req.created_at.isoformat(),
    }


def serialize_material(mat: ApplicationMaterial) -> dict:
    return {
        "id": mat.id,
        "family_id": mat.family_id,
        "family_title": mat.family.display_label,
        "version_id": mat.version_id,
        "version_number": mat.version.version_number if mat.version else None,
        "role": mat.role,
        "role_label": mat.get_role_display(),
        "filed_or_served": mat.filed_or_served,
        "filed_or_served_label": mat.get_filed_or_served_display(),
        "notes": mat.notes,
        "created_at": mat.created_at.isoformat(),
    }


def serialize_hearing(h: HearingOccurrence) -> dict:
    return {
        "id": h.id,
        "sequence_number": h.sequence_number,
        "status": h.status,
        "status_label": h.get_status_display(),
        # In the court's zone, so the screen can show the wall-clock time as given without
        # converting through the browser's (possibly older) time zone data.
        "scheduled_for": timezone.localtime(h.scheduled_for).isoformat() if h.scheduled_for else None,
        "scheduled_occurrence": occurrence(h.scheduled_for, timezone.get_current_timezone()),
        "duration_minutes": h.duration_minutes,
        "location": h.location,
        "judicial_officer": h.judicial_officer,
        "binder_edition_id": h.binder_edition_id,
        "what_happened": h.what_happened,
        "directions": h.directions,
        "created_at": h.created_at.isoformat(),
    }


def serialize_determination(det: CourtDetermination, hidden: set[int]) -> dict:
    """What someone typed about an order this case may not read stays stored, but is not shown."""
    unreadable = det.order_family_id in hidden
    order = None if unreadable else det.order_family
    return {
        "id": det.id,
        "hearing_id": det.hearing_id,
        "pronounced_on": det.pronounced_on.isoformat() if det.pronounced_on else None,
        "entered_on": det.entered_on.isoformat() if det.entered_on else None,
        "reasons_released_on": det.reasons_released_on.isoformat() if det.reasons_released_on else None,
        "judicial_officer": det.judicial_officer,
        "source_quality": det.source_quality,
        "source_quality_label": det.get_source_quality_display(),
        "order_family_id": order.id if order else None,
        "order_family_title": order.display_label if order else None,
        "costs_treatment": "" if unreadable else det.costs_treatment,
        "summary": "" if unreadable else det.summary,
        "terms": [order_terms.serialize_term(t, hidden) for t in det.terms.all()],
        "created_at": det.created_at.isoformat(),
    }


def _serialize_application_base(app: Application, kept: dict) -> dict:
    respondents = standing(app.respondents.all(), kept)
    applicant = kept.get(app.applicant_id, app.applicant)
    return {
        "id": app.id,
        "title": app.title,
        "route": app.route,
        "route_label": app.get_route_display(),
        "rule_profile_date": app.rule_profile_date.isoformat() if app.rule_profile_date else None,
        "status": app.status,
        "status_label": app.get_status_display(),
        "applicant_id": applicant.id if applicant else None,
        "applicant_name": party_name(applicant),
        "respondent_ids": [r.id for r in respondents],
        "respondents": [{"id": r.id, "name": party_name(r)} for r in respondents],
        # What was chosen (parties and groups) and every party that covers.
        "respondent_side": side_payload(app.respondent_links.all(), ""),
        "brought_by_other_side": app.brought_by_other_side,
        "notice_family_id": app.notice_family_id,
        "hearing_notice_family_id": app.hearing_notice_family_id,
        "notes": app.notes,
        "created_at": app.created_at.isoformat(),
        "updated_at": app.updated_at.isoformat(),
    }


# Hearings that will not go ahead on their date, or already did.
_NOT_AHEAD = frozenset({
    HearingOccurrence.Status.HEARD, HearingOccurrence.Status.DECISION_RESERVED, HearingOccurrence.Status.REMOVED,
    HearingOccurrence.Status.CONSENT_RESOLVED, HearingOccurrence.Status.ADJOURNED_GENERALLY,
    # It keeps the date it was moved from; the new date is a hearing of its own (as in court_calendar/ahead.py).
    HearingOccurrence.Status.ADJOURNED_DATE,
})


def _next_hearing(hearings) -> str | None:
    """The soonest hearing from today on, in the court's zone. One earlier today still counts until tomorrow."""
    today = timezone.localdate()
    ahead = [local for h in hearings if h.scheduled_for and h.status not in _NOT_AHEAD
             and (local := timezone.localtime(h.scheduled_for)).date() >= today]
    return min(ahead).isoformat() if ahead else None


def list_applications(proceeding: Proceeding) -> dict:
    qs = (
        Application.objects.filter(proceeding=proceeding)
        .select_related("applicant__party")
        .prefetch_related("respondents__party", "requests", "hearings",
                          Prefetch("determinations", queryset=pinpoints.readable_results(proceeding)))
    )
    items = []
    kept = kept_roles(pp for app in qs for pp in (app.applicant, *app.respondents.all()))
    for app in qs:
        row = _serialize_application_base(app, kept)
        row["request_count"] = len(app.requests.all())
        row["hearing_count"] = len(app.hearings.all())
        row["next_hearing_date"] = _next_hearing(app.hearings.all())
        row["determination_count"] = len(app.determinations.all())
        items.append(row)
    return {"applications": items}


def get_application_detail(proceeding: Proceeding, app_id: int) -> dict | None:
    app = (
        Application.objects.filter(proceeding=proceeding, id=app_id)
        .select_related("applicant__party")
        .prefetch_related(
            "respondents__party",
            Prefetch(
                "requests",
                queryset=ApplicationRequest.objects.select_related("claim").prefetch_related(
                    Prefetch(
                        "positions",
                        queryset=RequestResponsePosition.objects.select_related("respondent__party"),
                    )
                ),
            ),
            Prefetch(
                "materials",
                queryset=ApplicationMaterial.objects.select_related("family", "version"),
            ),
            "hearings",
            Prefetch(
                "determinations",
                queryset=pinpoints.readable_results(proceeding).select_related("order_family").prefetch_related(
                    Prefetch(
                        "terms",
                        queryset=pinpoints.readable_terms(proceeding).select_related(
                            "party_bound__party", "linked_task", "compliance_family", "source_version__family__doc_type"
                        ),
                    )
                ),
            ),
        )
        .first()
    )
    if app is None:
        return None
    kept = kept_roles([app.applicant, *app.respondents.all(),
                       *(p.respondent for r in app.requests.all() for p in r.positions.all())])
    show_kept(([t for d in app.determinations.all() for t in d.terms.all()], "party_bound"))
    data = _serialize_application_base(app, kept)
    data["requests"] = [serialize_request(r, kept) for r in app.requests.all()]
    data["materials"] = [serialize_material(m) for m in app.materials.all()]
    data["hearings"] = [serialize_hearing(h) for h in app.hearings.all()]
    hidden = pinpoints.hidden_families(proceeding)
    data["determinations"] = [serialize_determination(d, hidden) for d in app.determinations.all()]
    return data


@transaction.atomic
def create_application(proceeding: Proceeding, user, data: dict) -> Application:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("title is required")

    route = choice(data.get("route") or Application.Route.RULE_8_1, Application.Route, "route")
    status = choice(data.get("status") or Application.Status.PREPARING, Application.Status, "status")
    rule_profile_date = parse_day(data.get("rule_profile_date")) or date(2026, 10, 1)

    applicant = get_party(proceeding, data.get("applicant_id"), "applicant_id")
    notice_family = get_family(proceeding, data.get("notice_family_id"), "notice_family_id")
    hearing_notice_family = get_family(
        proceeding, data.get("hearing_notice_family_id"), "hearing_notice_family_id"
    )

    app = Application.objects.create(
        proceeding=proceeding,
        title=title,
        route=route,
        rule_profile_date=rule_profile_date,
        status=status,
        applicant=applicant,
        brought_by_other_side=bool(data.get("brought_by_other_side", False)),
        notice_family=notice_family,
        hearing_notice_family=hearing_notice_family,
        notes=str(data.get("notes", "")).strip(),
        created_by=user,
    )
    if data.get("respondent_ids") or data.get("respondent_group_ids"):
        set_respondents(app, data.get("respondent_ids"), data.get("respondent_group_ids"))
    return app


@transaction.atomic
def update_application(app: Application, data: dict) -> Application:
    proceeding = app.proceeding
    changed = []

    if "title" in data:
        title = str(data["title"]).strip()
        if not title:
            raise ValueError("title cannot be empty")
        app.title = title
        changed.append("title")
    if "route" in data:
        app.route = choice(data["route"], Application.Route, "route")
        changed.append("route")
    if "status" in data:
        app.status = choice(data["status"], Application.Status, "status")
        changed.append("status")
    if "rule_profile_date" in data:
        parsed = parse_day(data["rule_profile_date"])
        if parsed is None:
            raise ValueError("rule_profile_date cannot be null")
        app.rule_profile_date = parsed
        changed.append("rule_profile_date")
    if "applicant_id" in data:
        app.applicant = get_party(proceeding, data["applicant_id"], "applicant_id")
        changed.append("applicant")
    if "brought_by_other_side" in data:
        app.brought_by_other_side = bool(data["brought_by_other_side"])
        changed.append("brought_by_other_side")
    if "notice_family_id" in data:
        app.notice_family = get_family(proceeding, data["notice_family_id"], "notice_family_id")
        changed.append("notice_family")
    if "hearing_notice_family_id" in data:
        app.hearing_notice_family = get_family(
            proceeding, data["hearing_notice_family_id"], "hearing_notice_family_id"
        )
        changed.append("hearing_notice_family")
    if "notes" in data:
        app.notes = str(data["notes"] or "").strip()
        changed.append("notes")

    if changed:
        app.save(update_fields=[*changed, "updated_at"])

    if "respondent_ids" in data or "respondent_group_ids" in data:
        links = app.respondent_links.all()
        set_respondents(
            app,
            data["respondent_ids"] if "respondent_ids" in data else [l.party_id for l in links if l.party_id],
            data["respondent_group_ids"] if "respondent_group_ids" in data else [l.group_id for l in links if l.group_id],
        )

    return app


def add_request(app: Application, data: dict) -> ApplicationRequest:
    summary = str(data.get("summary", "")).strip()
    if not summary:
        raise ValueError("summary is required")

    disposition = choice(
        data.get("disposition") or ApplicationRequest.Disposition.PENDING,
        ApplicationRequest.Disposition,
        "disposition",
    )
    claim = _get_claim(app.proceeding, data.get("claim_id"))

    if "order_index" in data and data["order_index"] is not None:
        order_index = int(data["order_index"])
    else:
        max_idx = app.requests.aggregate(m=Max("order_index"))["m"] or 0
        order_index = max_idx + 1

    req = ApplicationRequest.objects.create(
        application=app,
        order_index=order_index,
        summary=summary,
        exact_text=str(data.get("exact_text", "")).strip(),
        factual_basis=str(data.get("factual_basis", "")).strip(),
        legal_basis=str(data.get("legal_basis", "")).strip(),
        draft_order_terms=str(data.get("draft_order_terms", "")).strip(),
        speaking_notes=str(data.get("speaking_notes", "")).strip(),
        claim=claim,
        disposition=disposition,
    )
    return ApplicationRequest.objects.select_related("claim").prefetch_related(
        "positions__respondent__party"
    ).get(pk=req.pk)


def update_request(req: ApplicationRequest, data: dict) -> ApplicationRequest:
    changed = []
    if "order_index" in data and data["order_index"] is not None:
        req.order_index = int(data["order_index"])
        changed.append("order_index")
    if "summary" in data:
        summary = str(data["summary"]).strip()
        if not summary:
            raise ValueError("summary cannot be empty")
        req.summary = summary
        changed.append("summary")
    for field in ("exact_text", "factual_basis", "legal_basis", "draft_order_terms", "speaking_notes"):
        if field in data:
            setattr(req, field, str(data[field] or "").strip())
            changed.append(field)
    if "claim_id" in data:
        req.claim = _get_claim(req.application.proceeding, data["claim_id"])
        changed.append("claim")
    if "disposition" in data:
        req.disposition = choice(
            data["disposition"], ApplicationRequest.Disposition, "disposition"
        )
        changed.append("disposition")
    if changed:
        req.save(update_fields=changed)
    return ApplicationRequest.objects.select_related("claim").prefetch_related(
        "positions__respondent__party"
    ).get(pk=req.pk)


def upsert_position(req: ApplicationRequest, data: dict) -> tuple[RequestResponsePosition, bool]:
    proceeding = req.application.proceeding
    respondent = get_party(proceeding, data.get("respondent_id"), "respondent_id")
    if respondent is None:
        raise ValueError("respondent_id is required")

    stance = choice(
        data.get("stance") or RequestResponsePosition.Stance.NO_RESPONSE,
        RequestResponsePosition.Stance,
        "stance",
    )
    source_version = None
    if data.get("source_version_id") not in (None, ""):
        source_version = DocumentFamilyVersion.objects.filter(
            family__proceeding=proceeding, id=data["source_version_id"]
        ).first()
        if source_version is None:
            raise ValueError("source_version_id does not belong to this proceeding")

    # A merged person's answer stays under their own role: change that one, never add a second for the same person.
    held = set(req.positions.values_list("respondent_id", flat=True))
    pos, created = RequestResponsePosition.objects.update_or_create(
        request=req,
        respondent_id=next((pk for pk in own_first(respondent) if pk in held), respondent.pk),
        defaults={
            "stance": stance,
            "source_version": source_version,
            "passage_ref": str(data.get("passage_ref", "")).strip(),
            "notes": str(data.get("notes", "")).strip(),
        },
    )
    pos = RequestResponsePosition.objects.select_related("respondent__party").get(pk=pos.pk)
    return pos, created


def attach_material(app: Application, data: dict) -> ApplicationMaterial:
    proceeding = app.proceeding
    family = get_family(proceeding, data.get("family_id"), "family_id")
    if family is None:
        raise ValueError("family_id is required")

    version = None
    if data.get("version_id") not in (None, ""):
        version = DocumentFamilyVersion.objects.filter(family=family, id=data["version_id"]).first()
        if version is None:
            raise ValueError("version_id does not belong to the specified family")

    role = choice(
        data.get("role") or ApplicationMaterial.Role.SUPPORTING_AFFIDAVIT,
        ApplicationMaterial.Role,
        "role",
    )
    filed_or_served = choice(
        data.get("filed_or_served") or ApplicationMaterial.FiledOrServed.SERVED_UNFILED,
        ApplicationMaterial.FiledOrServed,
        "filed_or_served",
    )

    mat = ApplicationMaterial.objects.create(
        application=app,
        family=family,
        version=version,
        role=role,
        filed_or_served=filed_or_served,
        notes=str(data.get("notes", "")).strip(),
    )
    return ApplicationMaterial.objects.select_related("family", "version").get(pk=mat.pk)


def add_hearing(app: Application, data: dict) -> HearingOccurrence:
    status = choice(
        data.get("status") or HearingOccurrence.Status.PROPOSED,
        HearingOccurrence.Status,
        "status",
    )
    scheduled_for = parse_instant(data.get("scheduled_for"))
    duration_minutes = (
        int(data["duration_minutes"]) if data.get("duration_minutes") not in (None, "") else None
    )
    binder_edition = _get_binder_edition(app.proceeding, data.get("binder_edition_id"))

    if "sequence_number" in data and data["sequence_number"] is not None:
        seq = int(data["sequence_number"])
    else:
        max_seq = app.hearings.aggregate(m=Max("sequence_number"))["m"] or 0
        seq = max_seq + 1

    return HearingOccurrence.objects.create(
        application=app,
        sequence_number=seq,
        status=status,
        scheduled_for=scheduled_for,
        duration_minutes=duration_minutes,
        location=str(data.get("location", "")).strip(),
        judicial_officer=str(data.get("judicial_officer", "")).strip(),
        binder_edition=binder_edition,
        what_happened=str(data.get("what_happened", "")).strip(),
        directions=str(data.get("directions", "")).strip(),
    )


def update_hearing(hearing: HearingOccurrence, data: dict) -> HearingOccurrence:
    changed = []
    if "status" in data:
        hearing.status = choice(data["status"], HearingOccurrence.Status, "status")
        changed.append("status")
    if "scheduled_for" in data:
        hearing.scheduled_for = parse_instant(data["scheduled_for"])
        changed.append("scheduled_for")
    if "duration_minutes" in data:
        hearing.duration_minutes = (
            int(data["duration_minutes"]) if data["duration_minutes"] not in (None, "") else None
        )
        changed.append("duration_minutes")
    for field in ("location", "judicial_officer", "what_happened", "directions"):
        if field in data:
            setattr(hearing, field, str(data[field] or "").strip())
            changed.append(field)
    if "binder_edition_id" in data:
        hearing.binder_edition = _get_binder_edition(
            hearing.application.proceeding, data["binder_edition_id"]
        )
        changed.append("binder_edition")
    if changed:
        hearing.save(update_fields=changed)
    return hearing


@transaction.atomic
def record_determination(app: Application, user, data: dict) -> CourtDetermination:
    proceeding = app.proceeding

    hearing = None
    if data.get("hearing_id") not in (None, ""):
        hearing = HearingOccurrence.objects.filter(application=app, id=data["hearing_id"]).first()
        if hearing is None:
            raise ValueError("hearing_id does not belong to this application")

    source_quality = choice(
        data.get("source_quality") or CourtDetermination.SourceQuality.PROVISIONAL_NOTE,
        CourtDetermination.SourceQuality,
        "source_quality",
    )
    order_family = get_family(proceeding, data.get("order_family_id"), "order_family_id")

    det = CourtDetermination.objects.create(
        application=app,
        hearing=hearing,
        pronounced_on=parse_day(data.get("pronounced_on")),
        entered_on=parse_day(data.get("entered_on")),
        reasons_released_on=parse_day(data.get("reasons_released_on")),
        judicial_officer=str(data.get("judicial_officer", "")).strip(),
        source_quality=source_quality,
        order_family=order_family,
        costs_treatment=str(data.get("costs_treatment", "")).strip(),
        summary=str(data.get("summary", "")).strip(),
        created_by=user,
    )

    dispositions_recorded: list[str] = []
    for item in data.get("request_dispositions") or []:
        req_id = item.get("request_id")
        req = ApplicationRequest.objects.filter(application=app, id=req_id).first()
        if req is None:
            raise ValueError(f"request_id {req_id} does not belong to this application")
        disp = choice(item.get("disposition", ""), ApplicationRequest.Disposition, "disposition")
        req.disposition = disp
        req.save(update_fields=["disposition"])
        dispositions_recorded.append(disp)

    terms_data = data.get("terms") or []
    for idx, tdata in enumerate(terms_data, start=1):
        order_terms.create(det, tdata, number=idx)

    if app.status not in (Application.Status.WITHDRAWN, Application.Status.RESOLVED):
        if dispositions_recorded and all(
            d == ApplicationRequest.Disposition.ADJOURNED for d in dispositions_recorded
        ) and not terms_data:
            app.status = Application.Status.ADJOURNED
        else:
            app.status = Application.Status.DECIDED
        app.save(update_fields=["status", "updated_at"])

    return CourtDetermination.objects.select_related("order_family").prefetch_related(
        Prefetch(
            "terms",
            queryset=OrderTerm.objects.select_related(
                "party_bound__party", "linked_task", "compliance_family", "source_version__family__doc_type"
            ),
        )
    ).get(pk=det.pk)
