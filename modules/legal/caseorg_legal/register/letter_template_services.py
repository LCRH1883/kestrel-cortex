"""Letter templates of a case: list, change, delete and download."""

from __future__ import annotations

from datetime import date

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils.text import slugify

from caseorg_core.cases.models import Party, PartyGroup, Proceeding

from .correspondence_models import CorrespondenceClassification, DeliveryMethod, LetterTemplate
from .letter_templates import ensure_letter_templates, render_letter_docx
from .correspondence_participants import _normalize_participants


def _parse_date(raw) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid date '{raw}'. Expected YYYY-MM-DD.") from exc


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
