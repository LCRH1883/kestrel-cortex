"""Reading the letters and emails of a case, with only the files it may see."""

from __future__ import annotations

from django.http import Http404

from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.parties import group_members
from caseorg_core.cases.roles import shown, with_doubles
from caseorg_core.correspondence.services.first_line import first_line
from caseorg_core.correspondence.services.search import ParsedMailQuery
from caseorg_core.documents import scope

from . import correspondence_search
from .correspondence_access import visible_entries
from .correspondence_models import CorrespondenceClassification, CorrespondenceEntry, CorrespondenceEntryVersion
from .correspondence_participants import participant_lists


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
    participants: dict | None = None,
) -> dict:
    versions = list(entry.versions.all())
    if participants is None:
        participants = participant_lists(proceeding, [entry])[entry.pk]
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
        "first_line": first_line([entry.body_text]),  # none for a scan: only a letter written here has body text
        "delivery_method": entry.delivery_method,
        "delivery_method_label": entry.get_delivery_method_display(),
        "status": entry.status,
        "status_label": entry.get_status_display(),
        "classification": entry.classification,
        "classification_label": cls_display,
        "classification_custom_label": entry.classification_label,
        **participants,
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
    party_ids: set[int] | None = None,
    party_group_id: int | None = None,
    person_ids: set[int] | None = None,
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
    if party_ids is not None:
        return any(p.get("kind") == "party" and p.get("id") in party_ids for p in all_parts)
    if person_ids is not None:
        return any(p.get("kind") == "person" and p.get("id") in person_ids for p in all_parts)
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
    written: ParsedMailQuery | None = None,
) -> dict:
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    entries = visible_entries(proceeding)
    if written is not None:
        entries = correspondence_search.written_entries(entries, written)
    entries = list(
        entries.select_related("template", "source_email", "promoted_evidence")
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
            group_member_ids = {pk for m in group_members(grp) for pk in with_doubles(m)}
    party_ids = person_ids = None  # a letter keeps the ids it was written with, also of records merged since
    if party_id is not None:
        role = shown(ProceedingParty.objects.filter(proceeding=proceeding, id=party_id).first())
        party_ids = with_doubles(role) if role else set()
    if person_id is not None:
        person_ids = with_merged([person_id])

    query = written or ParsedMailQuery(text=q.strip())
    selected = []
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
            party_ids=party_ids,
            party_group_id=party_group_id,
            person_ids=person_ids,
            group_member_ids=group_member_ids,
        ):
            continue

        selected.append(entry)

    rows = []
    people = participant_lists(proceeding, selected)
    for entry in selected:
        row = _serialize_entry(entry, proceeding, visible_item_ids, visible_dv_ids, participants=people[entry.pk])
        if correspondence_search.matches(row, entry.body_text, query):
            rows.append(row)

    return {
        "proceeding": proceeding.code,
        "counts": counts,
        "items": rows,
    }


def get_correspondence_entry(proceeding: Proceeding, entry_id: int) -> dict:
    entry = (
        visible_entries(proceeding).filter(id=entry_id)
        .select_related("template", "source_email", "promoted_evidence")
        .prefetch_related("versions__document_version__evidence_item")
        .first()
    )
    if entry is None:
        raise Http404("Correspondence item not found.")
    visible_item_ids, visible_dv_ids = scope.visible_item_and_version_ids(proceeding)
    return _serialize_entry(entry, proceeding, visible_item_ids, visible_dv_ids, include_body=True)
