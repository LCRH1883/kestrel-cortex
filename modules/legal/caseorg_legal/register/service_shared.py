"""What the register services share: visible files, and how versions and events are shown."""

from __future__ import annotations

from datetime import date, time

from django.db.models import Q
from django.http import Http404

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink

from . import endings
from .kept_uses import is_on_record
from .models import DocumentFamilyVersion, ProceduralEvent


def _visible_version_for_item(proceeding: Proceeding, label: str, version_num: int | None = None) -> tuple[DocumentVersion, Acquisition | None]:
    """Resolve an EvidenceItem + version strictly through documents.scope."""
    item = scope.item_or_404(proceeding, label)
    versions = scope.visible_versions(proceeding, item).select_related("blob").order_by("-number")
    if version_num is not None:
        dv = versions.filter(number=version_num).first()
    else:
        dv = versions.first()
    if dv is None:
        raise Http404("No permitted version for this evidence item in this proceeding.")
    acq = (
        scope.visible_acquisitions(proceeding)
        .filter(evidence_item=item, blob_id=dv.blob_id)
        .order_by("created_at")
        .first()
    )
    return dv, acq


def _detect_parent_correspondence(proceeding: Proceeding, dv: DocumentVersion) -> EvidenceItem | None:
    """If this DocumentVersion was extracted from a correspondence email, return that parent email (if visible)."""
    link = (
        FamilyLink.objects.filter(
            Q(child_version=dv) | Q(child_item_id=dv.evidence_item_id),
            parent_version__in=scope.all_visible_versions(proceeding),
        )
        .select_related("parent_version__evidence_item")
        .order_by("created_at")
        .first()
    )
    if link is None:
        return None
    return link.parent_version.evidence_item


def _version_is_visible(dv_id: int | None, visible_dv_ids: set[int]) -> bool:
    return dv_id is None or dv_id in visible_dv_ids


def _serialize_version(
    dfv: DocumentFamilyVersion,
    proceeding: Proceeding,
    visible_dv_ids: set[int],
    visible_item_ids: set[int],
    aliases_by_item: dict[int, list[str]],
    binder_counts_by_dv: dict[int, int],
) -> dict:
    dv = dfv.document_version if _version_is_visible(dfv.document_version_id, visible_dv_ids) else None
    corr = dfv.source_correspondence if (dfv.source_correspondence_id in visible_item_ids) else None
    flags = scope.flags_for(proceeding, dv.evidence_item) if dv else []
    ev_info = None
    if dv:
        ev_info = {
            "label": dv.evidence_item.label,
            "title": dv.evidence_item.title,
            "version": dv.number,
            "kind": dv.kind,
            "original_name": dv.original_name,
            "aliases": aliases_by_item.get(dv.evidence_item_id, []),
            "binder_leaves": binder_counts_by_dv.get(dv.id, 0),
            "flags": flags,
        }
    elif dfv.document_version_id is not None:
        # Underlying file exists but is restricted/not granted in this proceeding.
        ev_info = {"restricted": True}

    return {
        "id": dfv.id,
        "version_number": dfv.version_number,
        "role": dfv.role,
        "role_label": dfv.get_role_display(),
        "predecessor_id": dfv.predecessor_id,
        "meaningful_date": dfv.meaningful_date.isoformat() if dfv.meaningful_date else None,
        "date_kind": dfv.date_kind,
        "date_kind_label": dfv.get_date_kind_display(),
        "status": dfv.status,
        "status_label": dfv.get_status_display(),
        "is_current": dfv.is_current,
        "history_unknown": dfv.history_unknown,
        "summary": dfv.summary,
        "title": dfv.title,
        "on_record": is_on_record(dfv),
        "evidence": ev_info,
        "source_correspondence": (
            {"label": corr.label, "title": corr.title} if corr else None
        ),
        "paragraph_count": getattr(dfv, "paragraph_count", None)
        if hasattr(dfv, "paragraph_count")
        else dfv.paragraphs.count(),
        "created_at": dfv.created_at.isoformat(),
    }


def _serialize_event(ev: ProceduralEvent, visible_dv_ids: set[int], visible_item_ids: set[int]) -> dict:
    proof = ev.proof_version if (ev.proof_version_id in visible_dv_ids) else None
    corr = ev.source_correspondence if (ev.source_correspondence_id in visible_item_ids) else None
    recipients = []
    for r in ev.recipients.all():
        r_proof = r.proof_version if (r.proof_version_id in visible_dv_ids) else None
        recipients.append(
            {
                "id": r.id,
                "party_id": r.party_id,
                "recipient_name": r.recipient_name,
                "method": r.method,
                "method_label": r.get_method_display(),
                "served_on": r.served_on.isoformat() if r.served_on else None,
                "acknowledged": r.acknowledged,
                "notes": r.notes,
                "proof": (
                    {"label": r_proof.evidence_item.label, "version": r_proof.number} if r_proof else None
                ),
            }
        )
    return {
        "id": ev.id,
        "family_id": ev.family_id,
        "family_label": ev.family.display_label if ev.family_id else None,
        "family_class": ev.family.home_class if ev.family_id else None,
        "family_doc_type": ev.family.doc_type.name if ev.family_id else None,
        "family_form_number": (
            ev.family.form_number_override or ev.family.doc_type.form_number
            if ev.family_id
            else ""
        ),
        "family_version_id": ev.family_version_id,
        "version_number": ev.family_version.version_number if ev.family_version_id else None,
        "event_kind": ev.event_kind,
        "event_kind_label": ev.get_event_kind_display(),
        "replaced_by": endings.replacement(ev, visible_dv_ids),
        "actor_id": ev.actor_id,
        "actor_label": ev.actor.party.display_name if ev.actor_id else ev.actor_label,
        "event_date": ev.event_date.isoformat() if ev.event_date else None,
        "event_time": ev.event_time.strftime("%H:%M") if ev.event_time else None,
        "timezone": ev.timezone,
        "certainty": ev.certainty,
        "certainty_label": ev.get_certainty_display(),
        "title": ev.title,
        "notes": ev.notes,
        "proof": {"label": proof.evidence_item.label, "version": proof.number} if proof else None,
        "source_correspondence": {"label": corr.label, "title": corr.title} if corr else None,
        "claim": (
            {"id": ev.claim_id, "local_id": ev.claim.local_id, "title": ev.claim.title}
            if ev.claim_id
            else None
        ),
        "recipients": recipients,
        "recorded_at": ev.recorded_at.isoformat(),
    }


def _int_or_none(value) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _parse_date(val) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date: {val}") from exc


def _parse_time(val) -> time | None:
    if not val:
        return None
    if isinstance(val, time):
        return val
    try:
        return time.fromisoformat(str(val).strip())
    except ValueError as exc:
        raise ValueError(f"Invalid time: {val}") from exc
