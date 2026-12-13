"""Services for Case Correspondence (letters, emails, drafts, signed copies, templates, and evidence promotion)."""

from __future__ import annotations

from datetime import date
import hashlib
import io
import uuid

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils.text import slugify

from caseorg_core.cases.models import Party, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.groups import ensure_role_groups, list_groups
from caseorg_core.cases.parties import group_members
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.services import receipt as receipt_svc
from caseorg_core.documents import copies, intake, placement, scope
from caseorg_core.documents.models import Acquisition, DocumentVersion
from caseorg_legal.people.models import CaseRole

from .correspondence_models import (
    CorrespondenceClassification,
    CorrespondenceEntry,
    CorrespondenceEntryVersion,
    DeliveryMethod,
    LetterTemplate,
)
from .letter_templates import (
    ensure_letter_templates,
    party_contact_info,
    render_letter_docx,
)

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _parse_date(raw) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid date '{raw}'. Expected YYYY-MM-DD.") from exc


def _normalize_participants(raw) -> list[dict]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("Participants must be a list.")
    cleaned: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "custom").strip()
        if kind not in ("group", "party", "person", "custom"):
            kind = "custom"
        raw_id = item.get("id")
        parsed_id = int(raw_id) if isinstance(raw_id, int) or (isinstance(raw_id, str) and raw_id.isdigit()) else None
        name = str(item.get("name") or "").strip()[:240]
        if not name and parsed_id is None:
            continue
        cleaned.append({
            "kind": kind,
            "id": parsed_id,
            "name": name,
            "role_label": str(item.get("role_label") or "").strip()[:120],
            "email": str(item.get("email") or "").strip()[:320],
            "address": str(item.get("address") or "").strip()[:500],
        })
    return cleaned


def _enrich_participants(proceeding: Proceeding, items: list[dict]) -> list[dict]:
    """Ensure participant entries carry resolved names, roles, emails, and group member counts."""
    groups_by_id = {g.id: g for g in PartyGroup.objects.filter(proceeding=proceeding)}
    parties_by_id = {
        pp.id: pp for pp in ProceedingParty.objects.filter(proceeding=proceeding).select_related("party")
    }
    from caseorg_core.cases import case_people

    allowed_people = case_people.party_ids(proceeding)
    person_ids = [int(i["id"]) for i in items if i.get("kind") == "person" and i.get("id") and int(i["id"]) in allowed_people]
    people_by_id = {p.id: p for p in Party.objects.filter(id__in=person_ids)} if person_ids else {}

    out = []
    for item in items:
        kind = item.get("kind") or "custom"
        pid = item.get("id")
        rec = dict(item)
        if kind == "group" and pid in groups_by_id:
            g = groups_by_id[pid]
            members = group_members(g)
            rec["name"] = rec.get("name") or g.name
            rec["role_label"] = "Group"
            rec["member_names"] = [m.party.display_name for m in members]
        elif kind == "party" and pid in parties_by_id:
            pp = parties_by_id[pid]
            rec["name"] = rec.get("name") or pp.party.display_name
            rec["role_label"] = rec.get("role_label") or pp.get_role_display()
            if not rec.get("email") or not rec.get("address"):
                em, ad = party_contact_info(pp.party)
                rec["email"] = rec.get("email") or em
                rec["address"] = rec.get("address") or ad
        elif kind == "person" and pid in people_by_id:
            p = people_by_id[pid]
            rec["name"] = rec.get("name") or p.display_name
            if not rec.get("email") or not rec.get("address"):
                em, ad = party_contact_info(p)
                rec["email"] = rec.get("email") or em
                rec["address"] = rec.get("address") or ad
        out.append(rec)
    return out


# ------------------------------------------------------------------ recipient directory


def list_recipient_options(proceeding: Proceeding) -> dict:
    """Return all selectable senders/recipients: party groups, parties, and case people (lawyers, witnesses, etc.)."""
    ensure_role_groups(proceeding)
    groups = list_groups(proceeding)

    parties_rows = []
    for pp in (
        ProceedingParty.objects.filter(proceeding=proceeding)
        .exclude(status=ProceedingParty.Status.REMOVED)
        .select_related("party")
        .order_by("role", "order", "id")
    ):
        em, ad = party_contact_info(pp.party)
        parties_rows.append({
            "id": pp.id,
            "party_id": pp.party_id,
            "name": pp.party.display_name,
            "role": pp.role,
            "role_label": pp.get_role_display(),
            "side": pp.side,
            "email": em,
            "address": ad,
        })

    people_rows = []
    seen_person_ids: set[int] = set()
    for cr in (
        CaseRole.objects.filter(proceeding=proceeding)
        .select_related("party", "firm")
        .prefetch_related("acts_for__party")
        .order_by("role", "id")
    ):
        em, ad = party_contact_info(cr.party)
        acts_for_names = [a.party.display_name for a in cr.acts_for.all()]
        seen_person_ids.add(cr.party_id)
        people_rows.append({
            "id": cr.party_id,
            "case_role_id": cr.id,
            "name": cr.party.display_name,
            "role": cr.role,
            "role_label": cr.title or cr.get_role_display(),
            "side": cr.side,
            "firm_name": cr.firm.display_name if cr.firm_id else "",
            "acts_for": acts_for_names,
            "email": em,
            "address": ad,
        })

    return {
        "groups": groups,
        "parties": parties_rows,
        "people": people_rows,
    }


# ------------------------------------------------------------------ letter templates


def serialize_template(tpl: LetterTemplate) -> dict:
    return {
        "id": tpl.id,
        "code": tpl.code,
        "proceeding": tpl.proceeding.code if tpl.proceeding_id else None,
        "scope": "case" if tpl.proceeding_id else "global",
        "name": tpl.name,
        "audience": tpl.audience,
        "audience_label": tpl.get_audience_display(),
        "target_party": (
            {"id": tpl.target_party_id, "name": tpl.target_party.display_name, "kind": tpl.target_party.kind}
            if tpl.target_party_id
            else None
        ),
        "target_group": (
            {"id": tpl.target_group_id, "name": tpl.target_group.name}
            if tpl.target_group_id
            else None
        ),
        "default_classification": tpl.default_classification,
        "default_classification_label": tpl.default_classification_label or tpl.get_default_classification_display(),
        "default_delivery_method": tpl.default_delivery_method,
        "default_delivery_method_label": tpl.get_default_delivery_method_display(),
        "subject_template": tpl.subject_template,
        "body_template": tpl.body_template,
        "notes": tpl.notes,
        "is_system": tpl.is_system,
        "updated_at": tpl.updated_at.isoformat(),
    }


def list_letter_templates(proceeding: Proceeding, *, audience: str = "", q: str = "") -> list[dict]:
    ensure_letter_templates()
    qs = (
        LetterTemplate.objects.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
        .select_related("proceeding", "target_party", "target_group")
        .order_by("is_system", "-proceeding_id", "audience", "name", "id")
    )
    if audience:
        qs = qs.filter(audience=audience)
    term = q.strip().lower()
    rows = []
    for tpl in qs:
        if term:
            hay = " ".join([
                tpl.name,
                tpl.get_audience_display(),
                tpl.subject_template,
                tpl.notes,
                tpl.target_party.display_name if tpl.target_party_id else "",
                tpl.target_group.name if tpl.target_group_id else "",
            ]).lower()
            if term not in hay:
                continue
        rows.append(serialize_template(tpl))
    return rows


@transaction.atomic
def create_letter_template(proceeding: Proceeding, actor, payload: dict) -> dict:
    ensure_letter_templates()
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("Template name is required.")

    audience = (payload.get("audience") or LetterTemplate.Audience.GENERAL).strip()
    if audience not in LetterTemplate.Audience.values:
        raise ValueError(f"Invalid audience '{audience}'.")

    classification = (payload.get("default_classification") or CorrespondenceClassification.NONE).strip()
    if classification not in CorrespondenceClassification.values:
        raise ValueError(f"Invalid classification '{classification}'.")

    delivery = (payload.get("default_delivery_method") or DeliveryMethod.LETTER).strip()
    if delivery not in DeliveryMethod.values:
        raise ValueError(f"Invalid delivery method '{delivery}'.")

    scope_val = (payload.get("scope") or "case").strip()
    target_proceeding = proceeding if scope_val == "case" else None

    target_party = None
    if payload.get("target_party_id"):
        target_party = Party.objects.filter(id=payload["target_party_id"]).first()
        if target_party is None:
            raise ValueError("Selected person or party does not exist.")

    target_group = None
    if payload.get("target_group_id"):
        target_group = PartyGroup.objects.filter(proceeding=proceeding, id=payload["target_group_id"]).first()
        if target_group is None:
            raise ValueError("Selected party group does not belong to this case.")
        target_proceeding = proceeding

    tpl = LetterTemplate.objects.create(
        proceeding=target_proceeding,
        name=name[:200],
        audience=audience,
        target_party=target_party,
        target_group=target_group,
        default_classification=classification,
        default_classification_label=(payload.get("default_classification_label") or "").strip()[:80],
        default_delivery_method=delivery,
        subject_template=(payload.get("subject_template") or "").strip()[:300],
        body_template=(payload.get("body_template") or "").strip(),
        notes=(payload.get("notes") or "").strip(),
        is_system=False,
        created_by=actor,
    )
    return serialize_template(tpl)


@transaction.atomic
def update_letter_template(proceeding: Proceeding, template_id: int, payload: dict) -> dict:
    tpl = LetterTemplate.objects.filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding), id=template_id
    ).first()
    if tpl is None:
        raise Http404("Letter template not found.")
    if tpl.is_system:
        raise ValueError("Built-in templates cannot be overwritten directly; duplicate or save as a custom template.")

    if "name" in payload:
        name = (payload["name"] or "").strip()
        if not name:
            raise ValueError("Template name is required.")
        tpl.name = name[:200]
    if "audience" in payload:
        aud = str(payload["audience"] or "").strip()
        if aud not in LetterTemplate.Audience.values:
            raise ValueError(f"Invalid audience '{aud}'.")
        tpl.audience = aud
    if "default_classification" in payload:
        cls = str(payload["default_classification"] or "").strip()
        if cls not in CorrespondenceClassification.values:
            raise ValueError(f"Invalid classification '{cls}'.")
        tpl.default_classification = cls
    if "default_classification_label" in payload:
        tpl.default_classification_label = str(payload["default_classification_label"] or "").strip()[:80]
    if "default_delivery_method" in payload:
        dm = str(payload["default_delivery_method"] or "").strip()
        if dm not in DeliveryMethod.values:
            raise ValueError(f"Invalid delivery method '{dm}'.")
        tpl.default_delivery_method = dm
    if "subject_template" in payload:
        tpl.subject_template = str(payload["subject_template"] or "").strip()[:300]
    if "body_template" in payload:
        tpl.body_template = str(payload["body_template"] or "").strip()
    if "notes" in payload:
        tpl.notes = str(payload["notes"] or "").strip()
    if "scope" in payload:
        tpl.proceeding = proceeding if payload["scope"] == "case" else None
    if "target_party_id" in payload:
        pid = payload["target_party_id"]
        if pid is None or pid == "":
            tpl.target_party = None
        else:
            p = Party.objects.filter(id=pid).first()
            if p is None:
                raise ValueError("Selected person or party does not exist.")
            tpl.target_party = p
    if "target_group_id" in payload:
        gid = payload["target_group_id"]
        if gid is None or gid == "":
            tpl.target_group = None
        else:
            g = PartyGroup.objects.filter(proceeding=proceeding, id=gid).first()
            if g is None:
                raise ValueError("Selected party group does not belong to this case.")
            tpl.target_group = g
            tpl.proceeding = proceeding
    tpl.save()
    return serialize_template(tpl)


def delete_letter_template(proceeding: Proceeding, template_id: int) -> None:
    tpl = LetterTemplate.objects.filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding), id=template_id
    ).first()
    if tpl is None:
        raise Http404("Letter template not found.")
    if tpl.is_system:
        raise ValueError("Built-in starter templates cannot be deleted.")
    tpl.delete()


def download_template_docx(proceeding: Proceeding, template_id: int, payload: dict | None = None) -> tuple[str, bytes]:
    ensure_letter_templates()
    tpl = (
        LetterTemplate.objects.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding), id=template_id)
        .select_related("target_party", "target_group")
        .first()
    )
    if tpl is None:
        raise Http404("Letter template not found.")
    data = payload or {}
    from_entries = _normalize_participants(data.get("from_entries"))
    to_entries = _normalize_participants(data.get("to_entries"))
    cc_entries = _normalize_participants(data.get("cc_entries"))

    # If caller didn't override To:, pre-populate from the template's pinned person or party group.
    if not to_entries:
        if tpl.target_group_id:
            to_entries = [{"kind": "group", "id": tpl.target_group_id, "name": tpl.target_group.name}]
        elif tpl.target_party_id:
            to_entries = [{"kind": "person", "id": tpl.target_party_id, "name": tpl.target_party.display_name}]

    subject = (data.get("subject") or tpl.subject_template or tpl.name).strip()
    body = data.get("body_text") if "body_text" in data else tpl.body_template
    delivery = (data.get("delivery_method") or tpl.default_delivery_method).strip()
    classification = (data.get("classification") or tpl.default_classification).strip()
    cls_label = (data.get("classification_label") or tpl.default_classification_label).strip()
    letter_date = _parse_date(data.get("correspondence_date")) or date.today()

    raw = render_letter_docx(
        proceeding,
        subject=subject,
        body_text=body,
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        delivery_method=delivery,
        classification=classification,
        classification_label=cls_label,
        letter_date=letter_date,
    )
    fname = f"{slugify(tpl.name) or 'letter-template'}.docx"
    return fname, raw


# ------------------------------------------------------------------ correspondence entries


def _serialize_version(v: CorrespondenceEntryVersion, visible_dv_ids: set[int]) -> dict:
    dv = v.document_version if (v.document_version_id in visible_dv_ids) else None
    ev = None
    if dv:
        ev = {
            "label": dv.evidence_item.label,
            "title": dv.evidence_item.title,
            "version": dv.number,
            "kind": dv.kind,
            "original_name": dv.original_name,
        }
    elif v.document_version_id is not None:
        ev = {"restricted": True}
    return {
        "id": v.id,
        "version_number": v.version_number,
        "stage": v.stage,
        "stage_label": v.get_stage_display(),
        "dated_on": v.dated_on.isoformat() if v.dated_on else None,
        "summary": v.summary,
        "is_current": v.is_current,
        "has_body_snapshot": bool(v.body_snapshot),
        "evidence": ev,
        "created_at": v.created_at.isoformat(),
    }


def _serialize_entry(
    entry: CorrespondenceEntry,
    proceeding: Proceeding,
    visible_item_ids: set[int],
    visible_dv_ids: set[int],
    *,
    include_body: bool = False,
) -> dict:
    versions = list(entry.versions.all())
    source_email = None
    if entry.source_email_id and entry.source_email_id in visible_item_ids:
        source_email = {"label": entry.source_email.label, "title": entry.source_email.title}
    promoted = None
    if entry.promoted_evidence_id and entry.promoted_evidence_id in visible_item_ids:
        promoted = {"label": entry.promoted_evidence.label, "title": entry.promoted_evidence.title}

    cls_display = (
        entry.classification_label.strip()
        if entry.classification == CorrespondenceClassification.OTHER and entry.classification_label.strip()
        else entry.get_classification_display()
    )
    has_signed = entry.status in (CorrespondenceEntry.Status.SIGNED, CorrespondenceEntry.Status.SENT) or any(
        v.stage in (CorrespondenceEntryVersion.Stage.SIGNED, CorrespondenceEntryVersion.Stage.SENT_COPY)
        for v in versions
    )

    payload = {
        "id": entry.id,
        "proceeding": proceeding.code,
        "channel": entry.channel,
        "channel_label": entry.get_channel_display(),
        "direction": entry.direction,
        "direction_label": entry.get_direction_display(),
        "subject": entry.subject,
        "delivery_method": entry.delivery_method,
        "delivery_method_label": entry.get_delivery_method_display(),
        "status": entry.status,
        "status_label": entry.get_status_display(),
        "classification": entry.classification,
        "classification_label": cls_display,
        "classification_custom_label": entry.classification_label,
        "from_entries": _enrich_participants(proceeding, entry.from_entries or []),
        "to_entries": _enrich_participants(proceeding, entry.to_entries or []),
        "cc_entries": _enrich_participants(proceeding, entry.cc_entries or []),
        "correspondence_date": entry.correspondence_date.isoformat() if entry.correspondence_date else None,
        "signed_on": entry.signed_on.isoformat() if entry.signed_on else None,
        "sent_on": entry.sent_on.isoformat() if entry.sent_on else None,
        "template_id": entry.template_id,
        "template_name": entry.template.name if entry.template_id else None,
        "notes": entry.notes,
        "source_email": source_email,
        "promoted_evidence": promoted,
        "in_evidence": entry.in_evidence,
        "has_signed_version": has_signed,
        "version_count": len(versions),
        "versions": [_serialize_version(v, visible_dv_ids) for v in versions],
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
    }
    if include_body:
        payload["body_text"] = entry.body_text
    return payload


def _entry_matches_participant(
    entry: CorrespondenceEntry,
    *,
    party_id: int | None = None,
    party_group_id: int | None = None,
    person_id: int | None = None,
    group_member_ids: set[int] | None = None,
) -> bool:
    all_parts = [*(entry.from_entries or []), *(entry.to_entries or []), *(entry.cc_entries or [])]
    if party_group_id is not None:
        member_ids = group_member_ids or set()
        for p in all_parts:
            if p.get("kind") == "group" and p.get("id") == party_group_id:
                return True
            if p.get("kind") == "party" and p.get("id") in member_ids:
                return True
        return False
    if party_id is not None:
        return any(p.get("kind") == "party" and p.get("id") == party_id for p in all_parts)
    if person_id is not None:
        return any(p.get("kind") == "person" and p.get("id") == person_id for p in all_parts)
    return True


def list_correspondence_entries(
    proceeding: Proceeding,
    *,
    view: str = "all",
    classification: str = "",
    party_id: int | None = None,
    party_group_id: int | None = None,
    person_id: int | None = None,
    q: str = "",
) -> dict:
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    entries = list(
        CorrespondenceEntry.objects.filter(proceeding=proceeding)
        .select_related("template", "source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
    )

    counts = {
        "all": 0,
        "letters": 0,
        "emails": 0,
        "drafts": 0,
        "signed": 0,
        "evidence": 0,
        "privileged": 0,
        "settlement": 0,
    }

    group_member_ids: set[int] = set()
    if party_group_id is not None:
        grp = PartyGroup.objects.filter(proceeding=proceeding, id=party_group_id).first()
        if grp:
            group_member_ids = {m.id for m in group_members(grp)}

    term = q.strip().lower()
    rows = []
    for entry in entries:
        counts["all"] += 1
        if entry.channel == CorrespondenceEntry.Channel.EMAIL:
            counts["emails"] += 1
        else:
            counts["letters"] += 1
        if entry.status in (CorrespondenceEntry.Status.DRAFT, CorrespondenceEntry.Status.READY_FOR_SIGNATURE):
            counts["drafts"] += 1
        if entry.status in (CorrespondenceEntry.Status.SIGNED, CorrespondenceEntry.Status.SENT):
            counts["signed"] += 1
        if entry.in_evidence or entry.classification == CorrespondenceClassification.EVIDENCE:
            counts["evidence"] += 1
        if entry.classification == CorrespondenceClassification.PRIVILEGED:
            counts["privileged"] += 1
        if entry.classification == CorrespondenceClassification.WITHOUT_PREJUDICE:
            counts["settlement"] += 1

        if view == "letters" and entry.channel == CorrespondenceEntry.Channel.EMAIL:
            continue
        if view == "emails" and entry.channel != CorrespondenceEntry.Channel.EMAIL:
            continue
        if view == "drafts" and entry.status not in (
            CorrespondenceEntry.Status.DRAFT,
            CorrespondenceEntry.Status.READY_FOR_SIGNATURE,
        ):
            continue
        if view == "signed" and entry.status not in (
            CorrespondenceEntry.Status.SIGNED,
            CorrespondenceEntry.Status.SENT,
        ):
            continue
        if view == "evidence" and not (
            entry.in_evidence or entry.classification == CorrespondenceClassification.EVIDENCE
        ):
            continue
        if view == "privileged" and entry.classification != CorrespondenceClassification.PRIVILEGED:
            continue
        if view == "settlement" and entry.classification != CorrespondenceClassification.WITHOUT_PREJUDICE:
            continue
        if classification and entry.classification != classification:
            continue
        if not _entry_matches_participant(
            entry,
            party_id=party_id,
            party_group_id=party_group_id,
            person_id=person_id,
            group_member_ids=group_member_ids,
        ):
            continue

        if term:
            names = " ".join(
                str(p.get("name", ""))
                for p in (*(entry.from_entries or []), *(entry.to_entries or []), *(entry.cc_entries or []))
            )
            hay = " ".join([
                entry.subject,
                entry.notes,
                entry.body_text[:1000],
                names,
                entry.get_classification_display(),
                entry.classification_label,
                entry.source_email.label if entry.source_email_id else "",
                entry.promoted_evidence.label if entry.promoted_evidence_id else "",
            ]).lower()
            if term not in hay:
                continue

        rows.append(_serialize_entry(entry, proceeding, visible_item_ids, visible_dv_ids))

    return {
        "proceeding": proceeding.code,
        "counts": counts,
        "items": rows,
    }


def get_correspondence_entry(proceeding: Proceeding, entry_id: int) -> dict:
    entry = (
        CorrespondenceEntry.objects.filter(proceeding=proceeding, id=entry_id)
        .select_related("template", "source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
        .first()
    )
    if entry is None:
        raise Http404("Correspondence item not found.")
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    return _serialize_entry(entry, proceeding, visible_item_ids, visible_dv_ids, include_body=True)


def _visible_dv_for_label(proceeding: Proceeding, label: str, version_num: int | None = None) -> DocumentVersion:
    item = scope.item_or_404(proceeding, label)
    versions = scope.visible_versions(proceeding, item).select_related("blob").order_by("-number")
    dv = versions.filter(number=version_num).first() if version_num is not None else versions.first()
    if dv is None:
        raise Http404("No permitted file version for that evidence item in this case.")
    return dv


@transaction.atomic
def create_correspondence_entry(proceeding: Proceeding, actor, payload: dict) -> dict:
    subject = (payload.get("subject") or "").strip()
    if not subject:
        raise ValueError("Subject is required.")

    channel = (payload.get("channel") or CorrespondenceEntry.Channel.LETTER).strip()
    if channel not in CorrespondenceEntry.Channel.values:
        raise ValueError(f"Invalid channel '{channel}'.")

    direction = (payload.get("direction") or CorrespondenceEntry.Direction.OUTGOING).strip()
    if direction not in CorrespondenceEntry.Direction.values:
        raise ValueError(f"Invalid direction '{direction}'.")

    delivery = (payload.get("delivery_method") or (
        DeliveryMethod.EMAIL if channel == CorrespondenceEntry.Channel.EMAIL else DeliveryMethod.LETTER
    )).strip()
    if delivery not in DeliveryMethod.values:
        raise ValueError(f"Invalid delivery method '{delivery}'.")

    status = (payload.get("status") or CorrespondenceEntry.Status.DRAFT).strip()
    if status not in CorrespondenceEntry.Status.values:
        raise ValueError(f"Invalid status '{status}'.")

    classification = (payload.get("classification") or CorrespondenceClassification.NONE).strip()
    if classification not in CorrespondenceClassification.values:
        raise ValueError(f"Invalid classification '{classification}'.")

    from_entries = _normalize_participants(payload.get("from_entries"))
    to_entries = _normalize_participants(payload.get("to_entries"))
    cc_entries = _normalize_participants(payload.get("cc_entries"))

    corr_date = _parse_date(payload.get("correspondence_date"))
    signed_on = _parse_date(payload.get("signed_on"))
    sent_on = _parse_date(payload.get("sent_on"))

    template = None
    if payload.get("template_id"):
        template = LetterTemplate.objects.filter(
            Q(proceeding__isnull=True) | Q(proceeding=proceeding), id=payload["template_id"]
        ).first()

    source_email = None
    if payload.get("source_email_label"):
        source_email = scope.item_or_404(proceeding, str(payload["source_email_label"]).strip())

    dv = None
    if payload.get("evidence_label"):
        dv = _visible_dv_for_label(
            proceeding,
            str(payload["evidence_label"]).strip(),
            version_num=payload.get("evidence_version"),
        )

    in_evidence = bool(payload.get("in_evidence", False))
    promoted_evidence = dv.evidence_item if (in_evidence and dv is not None) else None

    body_text = str(payload.get("body_text") or "")
    entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=channel,
        direction=direction,
        subject=subject[:300],
        delivery_method=delivery,
        status=status,
        classification=classification,
        classification_label=str(payload.get("classification_label") or "").strip()[:80],
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        correspondence_date=corr_date,
        signed_on=signed_on,
        sent_on=sent_on,
        template=template,
        body_text=body_text,
        notes=str(payload.get("notes") or "").strip(),
        source_email=source_email,
        promoted_evidence=promoted_evidence,
        in_evidence=in_evidence,
        created_by=actor,
    )

    stage = (payload.get("version_stage") or "").strip()
    if stage not in CorrespondenceEntryVersion.Stage.values:
        if status == CorrespondenceEntry.Status.SIGNED:
            stage = CorrespondenceEntryVersion.Stage.SIGNED
        elif status == CorrespondenceEntry.Status.SENT:
            stage = CorrespondenceEntryVersion.Stage.SENT_COPY
        elif status == CorrespondenceEntry.Status.RECEIVED:
            stage = CorrespondenceEntryVersion.Stage.RECEIVED_COPY
        elif status == CorrespondenceEntry.Status.READY_FOR_SIGNATURE:
            stage = CorrespondenceEntryVersion.Stage.FOR_SIGNATURE
        else:
            stage = CorrespondenceEntryVersion.Stage.DRAFT

    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=1,
        stage=stage,
        document_version=dv,
        body_snapshot=body_text,
        dated_on=corr_date,
        summary=str(payload.get("version_summary") or "").strip()[:300],
        is_current=True,
        created_by=actor,
    )

    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def update_correspondence_entry(proceeding: Proceeding, entry_id: int, payload: dict) -> dict:
    entry = CorrespondenceEntry.objects.filter(proceeding=proceeding, id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")

    if "subject" in payload:
        subj = str(payload["subject"] or "").strip()
        if not subj:
            raise ValueError("Subject cannot be empty.")
        entry.subject = subj[:300]
    if "channel" in payload:
        ch = str(payload["channel"] or "").strip()
        if ch not in CorrespondenceEntry.Channel.values:
            raise ValueError(f"Invalid channel '{ch}'.")
        entry.channel = ch
    if "direction" in payload:
        d = str(payload["direction"] or "").strip()
        if d not in CorrespondenceEntry.Direction.values:
            raise ValueError(f"Invalid direction '{d}'.")
        entry.direction = d
    if "delivery_method" in payload:
        dm = str(payload["delivery_method"] or "").strip()
        if dm not in DeliveryMethod.values:
            raise ValueError(f"Invalid delivery method '{dm}'.")
        entry.delivery_method = dm
    if "status" in payload:
        st = str(payload["status"] or "").strip()
        if st not in CorrespondenceEntry.Status.values:
            raise ValueError(f"Invalid status '{st}'.")
        entry.status = st
    if "classification" in payload:
        cls = str(payload["classification"] or "").strip()
        if cls not in CorrespondenceClassification.values:
            raise ValueError(f"Invalid classification '{cls}'.")
        entry.classification = cls
    if "classification_label" in payload:
        entry.classification_label = str(payload["classification_label"] or "").strip()[:80]
    if "from_entries" in payload:
        entry.from_entries = _normalize_participants(payload["from_entries"])
    if "to_entries" in payload:
        entry.to_entries = _normalize_participants(payload["to_entries"])
    if "cc_entries" in payload:
        entry.cc_entries = _normalize_participants(payload["cc_entries"])
    if "correspondence_date" in payload:
        entry.correspondence_date = _parse_date(payload["correspondence_date"])
    if "signed_on" in payload:
        entry.signed_on = _parse_date(payload["signed_on"])
    if "sent_on" in payload:
        entry.sent_on = _parse_date(payload["sent_on"])
    if "body_text" in payload:
        entry.body_text = str(payload["body_text"] or "")
    if "notes" in payload:
        entry.notes = str(payload["notes"] or "").strip()
    if "in_evidence" in payload:
        entry.in_evidence = bool(payload["in_evidence"])

    entry.save()
    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def delete_correspondence_entry(proceeding: Proceeding, entry_id: int) -> None:
    entry = CorrespondenceEntry.objects.filter(proceeding=proceeding, id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    entry.delete()


@transaction.atomic
def add_correspondence_version(proceeding: Proceeding, entry_id: int, actor, payload: dict) -> dict:
    """Attach a new draft revision, signed copy, or sent copy to a CorrespondenceEntry."""
    entry = CorrespondenceEntry.objects.select_for_update().filter(proceeding=proceeding, id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")

    stage = (payload.get("stage") or CorrespondenceEntryVersion.Stage.SIGNED).strip()
    if stage not in CorrespondenceEntryVersion.Stage.values:
        raise ValueError(f"Invalid version stage '{stage}'.")

    dv = None
    if payload.get("evidence_label"):
        dv = _visible_dv_for_label(
            proceeding,
            str(payload["evidence_label"]).strip(),
            version_num=payload.get("evidence_version"),
        )

    body_snapshot = str(payload.get("body_snapshot") or entry.body_text)
    dated_on = _parse_date(payload.get("dated_on"))
    make_current = bool(payload.get("make_current", True))

    next_num = (
        entry.versions.order_by("-version_number").values_list("version_number", flat=True).first() or 0
    ) + 1
    if make_current:
        entry.versions.filter(is_current=True).update(is_current=False)

    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=next_num,
        stage=stage,
        document_version=dv,
        body_snapshot=body_snapshot,
        dated_on=dated_on,
        summary=str(payload.get("summary") or "").strip()[:300],
        is_current=make_current,
        created_by=actor,
    )

    # Advance entry status & dates when attaching a signed or sent copy
    changed = []
    if stage == CorrespondenceEntryVersion.Stage.SIGNED:
        entry.status = CorrespondenceEntry.Status.SIGNED
        changed.append("status")
        if dated_on and not entry.signed_on:
            entry.signed_on = dated_on
            changed.append("signed_on")
    elif stage == CorrespondenceEntryVersion.Stage.SENT_COPY:
        entry.status = CorrespondenceEntry.Status.SENT
        changed.append("status")
        if dated_on and not entry.sent_on:
            entry.sent_on = dated_on
            changed.append("sent_on")
    elif stage == CorrespondenceEntryVersion.Stage.FOR_SIGNATURE:
        entry.status = CorrespondenceEntry.Status.READY_FOR_SIGNATURE
        changed.append("status")
    if "body_snapshot" in payload and payload["body_snapshot"]:
        entry.body_text = body_snapshot
        changed.append("body_text")
    if changed:
        entry.save(update_fields=[*changed, "updated_at"])

    return get_correspondence_entry(proceeding, entry.id)


def download_entry_docx(proceeding: Proceeding, entry_id: int, *, version_id: int | None = None) -> tuple[str, bytes]:
    """Render the working letter or a saved text snapshot. Vault copies use scoped file downloads."""
    entry = CorrespondenceEntry.objects.filter(proceeding=proceeding, id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    body = entry.body_text
    letter_date = entry.correspondence_date
    stem = slugify(entry.subject)[:60] or f"correspondence-{entry.id}"
    if version_id is not None:
        version = entry.versions.filter(pk=version_id, document_version__isnull=True).first()
        if version is None:
            raise Http404("Letter version not found.")
        body = version.body_snapshot
        letter_date = version.dated_on or letter_date or version.created_at.date()
        stem += f"-v{version.version_number}"
    raw = render_letter_docx(
        proceeding,
        subject=entry.subject,
        body_text=body,
        from_entries=entry.from_entries or [],
        to_entries=entry.to_entries or [],
        cc_entries=entry.cc_entries or [],
        delivery_method=entry.delivery_method,
        classification=entry.classification,
        classification_label=entry.classification_label,
        letter_date=letter_date or date.today(),
    )
    return f"{stem}.docx", raw


@transaction.atomic
def create_correspondence_from_email(proceeding: Proceeding, actor, payload: dict) -> dict:
    """Link an imported email (EV-label) as a Case Correspondence entry using the receipt cutoff rule."""
    label = str(payload.get("email_label") or payload.get("label") or "").strip()
    if not label:
        raise ValueError("email_label is required.")

    item = scope.item_or_404(proceeding, label)
    corr = Correspondence.objects.filter(evidence_item=item).prefetch_related("participants__party").first()
    existing = CorrespondenceEntry.objects.filter(proceeding=proceeding, source_email=item).first()
    if existing is not None:
        return get_correspondence_entry(proceeding, existing.id)

    deemed = receipt_svc.deemed_date_for_correspondence(corr) if corr else None
    corr_date = _parse_date(payload.get("correspondence_date")) or (deemed.date if deemed else None)

    from_entries = _normalize_participants(payload.get("from_entries"))
    to_entries = _normalize_participants(payload.get("to_entries"))
    cc_entries = _normalize_participants(payload.get("cc_entries"))

    if corr and not (from_entries or to_entries):
        for p in corr.participants.all():
            rec = {
                "kind": "person" if p.party_id else "custom",
                "id": p.party_id,
                "name": p.party.display_name if p.party_id else (p.display_name or p.address),
                "role_label": "",
                "email": p.address,
                "address": "",
            }
            if p.role in ("from", "sender"):
                from_entries.append(rec)
            elif p.role == "to":
                to_entries.append(rec)
            elif p.role == "cc":
                cc_entries.append(rec)

    direction = (payload.get("direction") or "").strip()
    if direction not in CorrespondenceEntry.Direction.values:
        if corr and corr.direction == Correspondence.Direction.OUTGOING:
            direction = CorrespondenceEntry.Direction.OUTGOING
        else:
            direction = CorrespondenceEntry.Direction.INCOMING

    status = (payload.get("status") or (
        CorrespondenceEntry.Status.SENT
        if direction == CorrespondenceEntry.Direction.OUTGOING
        else CorrespondenceEntry.Status.RECEIVED
    )).strip()

    classification = (payload.get("classification") or CorrespondenceClassification.NONE).strip()
    if classification not in CorrespondenceClassification.values:
        classification = CorrespondenceClassification.NONE

    notes = str(payload.get("notes") or "").strip()
    if deemed and deemed.reason and deemed.reason not in notes:
        notes = f"{notes}\n{deemed.reason}".strip() if notes else deemed.reason

    dv = scope.visible_versions(proceeding, item).order_by("-number").first()
    subject = str(payload.get("subject") or (corr.subject if corr else "") or item.title or item.label).strip()

    entry = CorrespondenceEntry.objects.create(
        proceeding=proceeding,
        channel=CorrespondenceEntry.Channel.EMAIL,
        direction=direction,
        subject=subject[:300],
        delivery_method=DeliveryMethod.EMAIL,
        status=status,
        classification=classification,
        classification_label=str(payload.get("classification_label") or "").strip()[:80],
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        correspondence_date=corr_date,
        notes=notes,
        source_email=item,
        in_evidence=bool(payload.get("in_evidence", False)),
        promoted_evidence=item if payload.get("in_evidence") else None,
        created_by=actor,
    )
    CorrespondenceEntryVersion.objects.create(
        entry=entry,
        version_number=1,
        stage=(
            CorrespondenceEntryVersion.Stage.SENT_COPY
            if direction == CorrespondenceEntry.Direction.OUTGOING
            else CorrespondenceEntryVersion.Stage.RECEIVED_COPY
        ),
        document_version=dv,
        dated_on=corr_date,
        summary=f"Linked from email {item.label}",
        is_current=True,
        created_by=actor,
    )
    return get_correspondence_entry(proceeding, entry.id)


@transaction.atomic
def promote_correspondence_to_evidence(proceeding: Proceeding, entry_id: int, actor) -> dict:
    """Convert a letter into evidence: a separate evidence copy (EV-). The letter and its file stay in Correspondence."""
    entry = (
        CorrespondenceEntry.objects.select_for_update(of=("self",)).filter(proceeding=proceeding, id=entry_id)
        .select_related("source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
        .first()
    )
    if entry is None:
        raise Http404("Correspondence item not found.")

    ev_item = entry.promoted_evidence or entry.source_email
    if ev_item is None:
        # Use the newest attached vault file (e.g. Signed copy PDF) if one exists.
        for v in entry.versions.order_by("-version_number"):
            if v.document_version_id:
                ev_item = v.document_version.evidence_item
                break

    if ev_item is None:
        # Commit the rendered DOCX through the standard write-once vault intake service.
        fname, docx_bytes = download_entry_docx(proceeding, entry.id)
        sender_summary = ", ".join(
            p.get("name", "") for p in (entry.from_entries or []) if p.get("name")
        )[:200]
        result = intake.import_file(
            user=actor,
            stream=io.BytesIO(docx_bytes),
            filename=fname,
            proceeding=proceeding,
            request_id=f"corr-{entry.id}-{uuid.uuid4().hex[:12]}",
            meta=intake.ImportMeta(
                title=entry.subject[:300],
                method=Acquisition.Method.OWN_RECORDS,
                received_from=sender_summary,
                received_on=entry.correspondence_date,
            ),
            kind=DocumentVersion.Kind.DOCX,
            media_type=DOCX_MEDIA_TYPE,
            area="correspondence",  # the letter's own file is correspondence; evidence gets a copy below
        )
        ev_item = result.version.evidence_item
        dv = result.version
        cur = entry.versions.filter(is_current=True).first()
        if cur and cur.document_version_id is None:
            cur.document_version = dv
            cur.save(update_fields=["document_version"])
    else:
        # Ensure it has an active APPROVED grant in this proceeding.
        scope.item_or_404(proceeding, ev_item.label)

    if ev_item.area:
        # A letter or an email filed as correspondence (COR-) stays there; evidence gets its own copy (EV-).
        ev_item = copies.evidence_copy(ev_item, user=actor, proceeding=proceeding)
    else:
        # An older file still numbered as evidence: it is working evidence again, whatever area it was moved to.
        placement.place(proceeding, ev_item, "", user=actor)
    entry.promoted_evidence = ev_item
    entry.in_evidence = True
    if entry.classification == CorrespondenceClassification.NONE:
        entry.classification = CorrespondenceClassification.EVIDENCE
    entry.save(update_fields=["promoted_evidence", "in_evidence", "classification", "updated_at"])
    if entry.source_email_id:
        Correspondence.objects.filter(evidence_item_id=entry.source_email_id).update(in_evidence=True)
    return get_correspondence_entry(proceeding, entry.id)


class UploadConflict(ValueError):
    """A save key was reused with a different file or version details."""


@transaction.atomic
def upload_correspondence_version_file(
    proceeding: Proceeding,
    entry_id: int,
    actor,
    *,
    stream,
    filename: str,
    stage: str = CorrespondenceEntryVersion.Stage.SIGNED,
    dated_on_raw: str | None = None,
    summary: str = "",
    idempotency_key: str | None = None,
) -> dict:
    """Upload a signed PDF, edited DOCX, or other file directly as a new CorrespondenceEntryVersion."""
    entry = CorrespondenceEntry.objects.select_for_update().filter(proceeding=proceeding, id=entry_id).first()
    if entry is None:
        raise Http404("Correspondence item not found.")
    if stage not in CorrespondenceEntryVersion.Stage.values:
        raise ValueError(f"Invalid version stage '{stage}'.")

    # Intake and version creation commit together. Reuse intake's unique request ID rather
    # than storing a second retry key, scoped to the actor and this particular letter.
    if idempotency_key is None:
        idempotency_key = uuid.uuid4().hex
    elif not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise ValueError("idempotency_key must be between 1 and 128 characters.")
    key = f"{entry.id}:{actor.pk}:{idempotency_key}".encode()
    request_id = "corr-v-" + hashlib.sha256(key).hexdigest()[:56]
    summary = (summary or f"Uploaded {filename}")[:300]
    dated_on = _parse_date(dated_on_raw) if dated_on_raw else None
    sender_summary = ", ".join(
        p.get("name", "") for p in (entry.from_entries or []) if p.get("name")
    )[:200]
    result = intake.import_file(
        user=actor,
        stream=stream,
        filename=filename or f"correspondence-{entry.id}.bin",
        proceeding=proceeding,
        request_id=request_id,
        meta=intake.ImportMeta(
            title=f"{entry.subject[:240]} ({stage})",
            method=Acquisition.Method.OWN_RECORDS,
            received_from=sender_summary,
            received_on=dated_on or entry.correspondence_date,
        ),
        fallback_kind=DocumentVersion.Kind.OTHER,
        area="correspondence",  # a letter's own file is correspondence from the start, never evidence
    )
    if result.replayed:
        if not scope.visible_acquisitions(proceeding).filter(pk=result.acquisition.pk).exists():
            raise Http404("Letter version not found.")
        previous = entry.versions.filter(document_version=result.version, created_by=actor).first()
        if (
            previous is None
            or previous.stage != stage
            or previous.dated_on != dated_on
            or previous.summary != summary
            or hashlib.file_digest(stream, "sha256").hexdigest() != result.acquisition.blob.sha256
        ):
            raise UploadConflict("This save key has already been used for a different upload.")
        return get_correspondence_entry(proceeding, entry.id)
    return add_correspondence_version(
        proceeding,
        entry.id,
        actor,
        {
            "stage": stage,
            "evidence_label": result.version.evidence_item.label,
            "evidence_version": result.version.number,
            "dated_on": dated_on.isoformat() if dated_on else None,
            "summary": summary,
        },
    )
