"""Service layer for applications, relief requests, hearings, determinations, and order terms."""

from datetime import date, datetime

from django.db import transaction
from django.db.models import Max, Prefetch
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from caseorg_core.cases.groups import side_payload
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.parties import covered_by_links, replace_selection
from caseorg_core.tasks.models import Task
from caseorg_legal.binders.models import BinderEdition
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion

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
    app.respondents.set([c.party for c in covered_by_links(app.respondent_links.all())])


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


def _party_name(pp: ProceedingParty | None) -> str:
    if pp is None:
        return ""
    return pp.party.display_name


def _parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        parsed = parse_date(value.strip())
        if parsed is None:
            raise ValueError(f"Invalid date: {value!r}")
        return parsed
    raise ValueError(f"Invalid date: {value!r}")


def _parse_datetime(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        raw = value.strip()
        parsed = parse_datetime(raw)
        if parsed is None:
            d = parse_date(raw)
            if d is not None:
                parsed = datetime(d.year, d.month, d.day)
        if parsed is None:
            raise ValueError(f"Invalid datetime: {value!r}")
        # A time without an offset (e.g. a datetime-local field) is wall-clock time in the
        # court's zone; store it as that instant rather than as a naive value.
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed)
        return parsed
    raise ValueError(f"Invalid datetime: {value!r}")


def _validate_choice(value: str, choices_cls, field_name: str) -> str:
    valid = {c[0] for c in choices_cls.choices}
    if value not in valid:
        raise ValueError(f"Invalid {field_name}: {value!r}")
    return value


def _get_party(proceeding: Proceeding, party_id, field_name: str = "party") -> ProceedingParty | None:
    if party_id in (None, ""):
        return None
    pp = ProceedingParty.objects.select_related("party").filter(
        proceeding=proceeding, id=party_id
    ).first()
    if pp is None:
        raise ValueError(f"{field_name} {party_id} does not belong to proceeding {proceeding.code}")
    return pp


def _get_family(proceeding: Proceeding, family_id, field_name: str = "family") -> DocumentFamily | None:
    if family_id in (None, ""):
        return None
    fam = DocumentFamily.objects.filter(proceeding=proceeding, id=family_id).first()
    if fam is None:
        raise ValueError(f"{field_name} {family_id} does not belong to proceeding {proceeding.code}")
    return fam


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


def serialize_position(pos: RequestResponsePosition) -> dict:
    return {
        "id": pos.id,
        "respondent_id": pos.respondent_id,
        "respondent_name": _party_name(pos.respondent),
        "stance": pos.stance,
        "stance_label": pos.get_stance_display(),
        "source_version_id": pos.source_version_id,
        "passage_ref": pos.passage_ref,
        "notes": pos.notes,
        "updated_at": pos.updated_at.isoformat(),
    }


def serialize_request(req: ApplicationRequest) -> dict:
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
        "positions": [serialize_position(p) for p in req.positions.all()],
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
        "duration_minutes": h.duration_minutes,
        "location": h.location,
        "judicial_officer": h.judicial_officer,
        "binder_edition_id": h.binder_edition_id,
        "what_happened": h.what_happened,
        "directions": h.directions,
        "created_at": h.created_at.isoformat(),
    }


def serialize_term(term: OrderTerm) -> dict:
    return {
        "id": term.id,
        "determination_id": term.determination_id,
        "request_id": term.request_id,
        "term_number": term.term_number,
        "kind": term.kind,
        "kind_label": term.get_kind_display(),
        "exact_text": term.exact_text,
        "party_bound_id": term.party_bound_id,
        "party_bound_name": _party_name(term.party_bound),
        "due_date": term.due_date.isoformat() if term.due_date else None,
        "trigger_event": term.trigger_event,
        "status": term.status,
        "status_label": term.get_status_display(),
        "linked_task_id": term.linked_task_id,
        "linked_task_status": term.linked_task.status if term.linked_task else None,
        "compliance_family_id": term.compliance_family_id,
        "compliance_family_title": term.compliance_family.display_label if term.compliance_family else None,
        "notes": term.notes,
        "created_at": term.created_at.isoformat(),
    }


def serialize_determination(det: CourtDetermination) -> dict:
    return {
        "id": det.id,
        "hearing_id": det.hearing_id,
        "pronounced_on": det.pronounced_on.isoformat() if det.pronounced_on else None,
        "entered_on": det.entered_on.isoformat() if det.entered_on else None,
        "reasons_released_on": det.reasons_released_on.isoformat() if det.reasons_released_on else None,
        "judicial_officer": det.judicial_officer,
        "source_quality": det.source_quality,
        "source_quality_label": det.get_source_quality_display(),
        "order_family_id": det.order_family_id,
        "order_family_title": det.order_family.display_label if det.order_family else None,
        "costs_treatment": det.costs_treatment,
        "summary": det.summary,
        "terms": [serialize_term(t) for t in det.terms.all()],
        "created_at": det.created_at.isoformat(),
    }


def _serialize_application_base(app: Application) -> dict:
    respondents = list(app.respondents.all())
    return {
        "id": app.id,
        "title": app.title,
        "route": app.route,
        "route_label": app.get_route_display(),
        "rule_profile_date": app.rule_profile_date.isoformat() if app.rule_profile_date else None,
        "status": app.status,
        "status_label": app.get_status_display(),
        "applicant_id": app.applicant_id,
        "applicant_name": _party_name(app.applicant),
        "respondent_ids": [r.id for r in respondents],
        "respondents": [{"id": r.id, "name": _party_name(r)} for r in respondents],
        # What was chosen (parties and groups) and every party that covers.
        "respondent_side": side_payload(app.respondent_links.all(), ""),
        "brought_by_other_side": app.brought_by_other_side,
        "notice_family_id": app.notice_family_id,
        "hearing_notice_family_id": app.hearing_notice_family_id,
        "notes": app.notes,
        "created_at": app.created_at.isoformat(),
        "updated_at": app.updated_at.isoformat(),
    }


def list_applications(proceeding: Proceeding) -> dict:
    qs = (
        Application.objects.filter(proceeding=proceeding)
        .select_related("applicant__party")
        .prefetch_related("respondents__party", "requests", "hearings", "determinations")
    )
    items = []
    for app in qs:
        row = _serialize_application_base(app)
        row["request_count"] = len(app.requests.all())
        row["hearing_count"] = len(app.hearings.all())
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
                queryset=CourtDetermination.objects.select_related("order_family").prefetch_related(
                    Prefetch(
                        "terms",
                        queryset=OrderTerm.objects.select_related(
                            "party_bound__party", "linked_task", "compliance_family"
                        ),
                    )
                ),
            ),
        )
        .first()
    )
    if app is None:
        return None
    data = _serialize_application_base(app)
    data["requests"] = [serialize_request(r) for r in app.requests.all()]
    data["materials"] = [serialize_material(m) for m in app.materials.all()]
    data["hearings"] = [serialize_hearing(h) for h in app.hearings.all()]
    data["determinations"] = [serialize_determination(d) for d in app.determinations.all()]
    return data


@transaction.atomic
def create_application(proceeding: Proceeding, user, data: dict) -> Application:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("title is required")

    route = _validate_choice(data.get("route") or Application.Route.RULE_8_1, Application.Route, "route")
    status = _validate_choice(data.get("status") or Application.Status.PREPARING, Application.Status, "status")
    rule_profile_date = _parse_date(data.get("rule_profile_date")) or date(2026, 10, 1)

    applicant = _get_party(proceeding, data.get("applicant_id"), "applicant_id")
    notice_family = _get_family(proceeding, data.get("notice_family_id"), "notice_family_id")
    hearing_notice_family = _get_family(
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
        app.route = _validate_choice(data["route"], Application.Route, "route")
        changed.append("route")
    if "status" in data:
        app.status = _validate_choice(data["status"], Application.Status, "status")
        changed.append("status")
    if "rule_profile_date" in data:
        parsed = _parse_date(data["rule_profile_date"])
        if parsed is None:
            raise ValueError("rule_profile_date cannot be null")
        app.rule_profile_date = parsed
        changed.append("rule_profile_date")
    if "applicant_id" in data:
        app.applicant = _get_party(proceeding, data["applicant_id"], "applicant_id")
        changed.append("applicant")
    if "brought_by_other_side" in data:
        app.brought_by_other_side = bool(data["brought_by_other_side"])
        changed.append("brought_by_other_side")
    if "notice_family_id" in data:
        app.notice_family = _get_family(proceeding, data["notice_family_id"], "notice_family_id")
        changed.append("notice_family")
    if "hearing_notice_family_id" in data:
        app.hearing_notice_family = _get_family(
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

    disposition = _validate_choice(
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
        req.disposition = _validate_choice(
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
    respondent = _get_party(proceeding, data.get("respondent_id"), "respondent_id")
    if respondent is None:
        raise ValueError("respondent_id is required")

    stance = _validate_choice(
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

    pos, created = RequestResponsePosition.objects.update_or_create(
        request=req,
        respondent=respondent,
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
    family = _get_family(proceeding, data.get("family_id"), "family_id")
    if family is None:
        raise ValueError("family_id is required")

    version = None
    if data.get("version_id") not in (None, ""):
        version = DocumentFamilyVersion.objects.filter(family=family, id=data["version_id"]).first()
        if version is None:
            raise ValueError("version_id does not belong to the specified family")

    role = _validate_choice(
        data.get("role") or ApplicationMaterial.Role.SUPPORTING_AFFIDAVIT,
        ApplicationMaterial.Role,
        "role",
    )
    filed_or_served = _validate_choice(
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
    status = _validate_choice(
        data.get("status") or HearingOccurrence.Status.PROPOSED,
        HearingOccurrence.Status,
        "status",
    )
    scheduled_for = _parse_datetime(data.get("scheduled_for"))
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
        hearing.status = _validate_choice(data["status"], HearingOccurrence.Status, "status")
        changed.append("status")
    if "scheduled_for" in data:
        hearing.scheduled_for = _parse_datetime(data["scheduled_for"])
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

    source_quality = _validate_choice(
        data.get("source_quality") or CourtDetermination.SourceQuality.PROVISIONAL_NOTE,
        CourtDetermination.SourceQuality,
        "source_quality",
    )
    order_family = _get_family(proceeding, data.get("order_family_id"), "order_family_id")

    det = CourtDetermination.objects.create(
        application=app,
        hearing=hearing,
        pronounced_on=_parse_date(data.get("pronounced_on")),
        entered_on=_parse_date(data.get("entered_on")),
        reasons_released_on=_parse_date(data.get("reasons_released_on")),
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
        disp = _validate_choice(item.get("disposition", ""), ApplicationRequest.Disposition, "disposition")
        req.disposition = disp
        req.save(update_fields=["disposition"])
        dispositions_recorded.append(disp)

    terms_data = data.get("terms") or []
    for idx, tdata in enumerate(terms_data, start=1):
        exact_text = str(tdata.get("exact_text", "")).strip()
        if not exact_text:
            raise ValueError("exact_text is required for each order term")
        req = None
        if tdata.get("request_id") not in (None, ""):
            req = ApplicationRequest.objects.filter(application=app, id=tdata["request_id"]).first()
            if req is None:
                raise ValueError(f"term request_id {tdata['request_id']} does not belong to this application")
        kind = _validate_choice(
            tdata.get("kind") or OrderTerm.Kind.OPERATIVE_TERM, OrderTerm.Kind, "kind"
        )
        party_bound = _get_party(proceeding, tdata.get("party_bound_id"), "party_bound_id")
        term_number = int(tdata["term_number"]) if tdata.get("term_number") not in (None, "") else idx
        OrderTerm.objects.create(
            determination=det,
            request=req,
            term_number=term_number,
            kind=kind,
            exact_text=exact_text,
            party_bound=party_bound,
            due_date=_parse_date(tdata.get("due_date")),
            trigger_event=str(tdata.get("trigger_event", "")).strip(),
            notes=str(tdata.get("notes", "")).strip(),
        )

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
                "party_bound__party", "linked_task", "compliance_family"
            ),
        )
    ).get(pk=det.pk)


def _serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "assignee": task.assignee,
        "source_kind": task.source_kind,
        "source_label": task.source_label,
        "source_url": task.source_url,
        "claim_local_id": task.claim_local_id,
    }


@transaction.atomic
def create_task_for_term(term: OrderTerm, user, data: dict | None = None) -> tuple[Task, OrderTerm, bool]:
    term = OrderTerm.objects.select_for_update(of=("self",)).select_related(
        "determination__application__proceeding",
        "party_bound__party",
        "request__claim",
        "linked_task",
        "compliance_family",
    ).get(pk=term.pk)

    if term.linked_task is not None:
        return term.linked_task, term, False

    app = term.determination.application
    proceeding = app.proceeding
    data = data or {}
    custom_title = str(data.get("title", "")).strip()
    if custom_title:
        title = custom_title[:300]
    else:
        snippet = term.exact_text.strip().splitlines()[0][:200]
        title = f"Order term {term.term_number}: {snippet}"[:300]

    claim_local_id = term.request.claim.local_id if term.request and term.request.claim else ""
    task = Task.objects.create(
        proceeding=proceeding,
        title=title,
        description=term.exact_text,
        due_date=term.due_date,
        assignee=_party_name(term.party_bound)[:120],
        source_kind="order_term",
        source_label=f"{app.title} · Term {term.term_number}"[:200],
        source_url=f"/c/{proceeding.code}/applications/{app.id}",
        claim_local_id=claim_local_id,
        created_by=user,
    )
    term.linked_task = task
    term.save(update_fields=["linked_task"])
    return task, term, True


def update_term(term: OrderTerm, data: dict) -> OrderTerm:
    proceeding = term.determination.application.proceeding
    changed = []
    if "status" in data:
        term.status = _validate_choice(data["status"], OrderTerm.Status, "status")
        changed.append("status")
    if "compliance_family_id" in data:
        term.compliance_family = _get_family(
            proceeding, data["compliance_family_id"], "compliance_family_id"
        )
        changed.append("compliance_family")
    if "notes" in data:
        term.notes = str(data["notes"] or "").strip()
        changed.append("notes")
    if "due_date" in data:
        term.due_date = _parse_date(data["due_date"])
        changed.append("due_date")
    if "trigger_event" in data:
        term.trigger_event = str(data["trigger_event"] or "").strip()
        changed.append("trigger_event")
    if "party_bound_id" in data:
        term.party_bound = _get_party(proceeding, data["party_bound_id"], "party_bound_id")
        changed.append("party_bound")
    if "exact_text" in data:
        exact_text = str(data["exact_text"]).strip()
        if not exact_text:
            raise ValueError("exact_text cannot be empty")
        term.exact_text = exact_text
        changed.append("exact_text")
    if "kind" in data:
        term.kind = _validate_choice(data["kind"], OrderTerm.Kind, "kind")
        changed.append("kind")
    if changed:
        term.save(update_fields=changed)
    return OrderTerm.objects.select_related(
        "party_bound__party", "linked_task", "compliance_family"
    ).get(pk=term.pk)
