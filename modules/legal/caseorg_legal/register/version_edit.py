"""Correcting a court document's versions and its procedural events (filing, service…) after they were recorded.

Only the register's own records change: the files themselves are never altered. A version's file can be changed
only while no paragraphs are mapped to it, since those paragraphs point into that file.
"""

from __future__ import annotations

from django.db import transaction
from django.http import Http404

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.documents import scope

from . import filers
from .endings import is_addition
from .models import DocumentFamily, DocumentFamilyVersion, ProceduralEvent
from .services import _parse_date, _parse_time, _visible_version_for_item, replacing_family, write_recipients


def _family(proceeding: Proceeding, family_id: int) -> DocumentFamily:
    family = DocumentFamily.objects.select_for_update().filter(proceeding=proceeding, id=family_id).first()
    if family is None:
        raise Http404("Document family not found.")
    return family


@transaction.atomic
def update_family_version(proceeding: Proceeding, family_id: int, version_id: int, payload: dict) -> DocumentFamilyVersion:
    """Change the given fields of one version; fields left out of ``payload`` stay as they are."""
    family = _family(proceeding, family_id)
    dfv = family.versions.filter(id=version_id).first()
    if dfv is None:
        raise Http404("Version not found.")
    fields: set[str] = set()

    if "role" in payload:
        if payload["role"] not in DocumentFamilyVersion.Role.values:
            raise ValueError("Invalid version role.")
        dfv.role = payload["role"]
        fields.add("role")

    if "meaningful_date" in payload or "date_kind" in payload:
        date = _parse_date(payload.get("meaningful_date", dfv.meaningful_date and dfv.meaningful_date.isoformat()))
        kind = payload.get("date_kind", dfv.date_kind)
        if kind not in DocumentFamilyVersion.DateKind.values or date is None:
            kind = DocumentFamilyVersion.DateKind.UNKNOWN
        dfv.meaningful_date, dfv.date_kind = date, kind
        if date is not None:
            dfv.history_unknown = False
        fields |= {"meaningful_date", "date_kind", "history_unknown"}

    if "status" in payload:
        if payload["status"] not in DocumentFamilyVersion.Status.values:
            raise ValueError("Invalid version status.")
        dfv.status = payload["status"]
        fields.add("status")

    if "summary" in payload:
        dfv.summary = (payload.get("summary") or "").strip()
        fields.add("summary")
    if "title" in payload:
        dfv.title = " ".join(str(payload.get("title") or "").split())[:300]
        fields.add("title")

    if "source_correspondence_label" in payload:
        label = (payload.get("source_correspondence_label") or "").strip()
        dfv.source_correspondence = scope.item_or_404(proceeding, label) if label else None
        fields.add("source_correspondence")

    if "evidence_label" in payload:
        label = (payload.get("evidence_label") or "").strip()
        if dfv.paragraphs.exists():
            raise ValueError("Paragraphs are mapped to this version's file, so its file cannot be changed.")
        if label:
            dfv.document_version, dfv.acquisition = _visible_version_for_item(
                proceeding, label, version_num=payload.get("evidence_version")
            )
        else:
            dfv.document_version, dfv.acquisition = None, None
        fields |= {"document_version", "acquisition"}

    if payload.get("make_current") and not dfv.is_current:
        if is_addition(dfv):
            raise ValueError("A supplement is read together with the current version, so it can't take its place.")
        family.versions.filter(is_current=True).exclude(id=dfv.id).update(
            is_current=False, status=DocumentFamilyVersion.Status.HISTORICAL
        )
        dfv.is_current = True
        if "status" not in payload:
            dfv.status = DocumentFamilyVersion.Status.ACTIVE
        fields |= {"is_current", "status"}

    if fields:
        dfv.save(update_fields=sorted(fields))
    if "document_version" in fields and dfv.document_version_id:
        from .separate import make_court_file

        make_court_file(dfv.document_version.evidence_item)  # court documents are not evidence
        dfv.refresh_from_db()
    if dfv.is_current and fields & {"title", "is_current"}:
        from .names import follow_current

        follow_current(family)
    if dfv.document_version_id and family.is_paper_only:
        family.is_paper_only = False
        family.save(update_fields=["is_paper_only", "updated_at"])
    return dfv


def _event(proceeding: Proceeding, family: DocumentFamily, event_id: int) -> ProceduralEvent:
    ev = ProceduralEvent.objects.select_for_update().filter(proceeding=proceeding, family=family, id=event_id).first()
    if ev is None:
        raise Http404("Event not found.")
    return ev


@transaction.atomic
def update_procedural_event(proceeding: Proceeding, family_id: int, event_id: int, payload: dict) -> ProceduralEvent:
    """Change the given fields of an event. ``recipients``, when given, replaces the whole list of who was served."""
    family = _family(proceeding, family_id)
    ev = _event(proceeding, family, event_id)
    fields: set[str] = set()

    if "event_kind" in payload:
        if payload["event_kind"] not in ProceduralEvent.Kind.values:
            raise ValueError("Invalid procedural event kind.")
        ev.event_kind = payload["event_kind"]
        fields.add("event_kind")
    if "event_kind" in payload or "replaced_by_id" in payload:
        ev.replaced_by = replacing_family(proceeding, family, ev.event_kind, payload.get("replaced_by_id", ev.replaced_by_id))
        fields.add("replaced_by")
    if "family_version_id" in payload:
        vid = payload.get("family_version_id")
        ev.family_version = family.versions.filter(id=vid).first() if vid else None
        if vid and ev.family_version is None:
            raise ValueError("That version is not part of this document.")
        fields.add("family_version")
    if "event_date" in payload:
        ev.event_date = _parse_date(payload.get("event_date"))
        fields.add("event_date")
    if "event_time" in payload:
        ev.event_time = _parse_time(payload.get("event_time"))
        fields.add("event_time")
    if "certainty" in payload:
        if payload["certainty"] not in ProceduralEvent.Certainty.values:
            raise ValueError("Invalid certainty.")
        ev.certainty = payload["certainty"]
        fields.add("certainty")
    if "title" in payload:
        title = (payload.get("title") or "").strip()
        ev.title = title or f"{ProceduralEvent.Kind(ev.event_kind).label}: {family.display_label}"
        fields.add("title")
    if "notes" in payload:
        ev.notes = (payload.get("notes") or "").strip()
        fields.add("notes")
    if "actor_id" in payload:
        pid = payload.get("actor_id")
        ev.actor = ProceedingParty.objects.filter(proceeding=proceeding, id=pid).first() if pid else None
        ev.actor_label = filers.name_of(ev.actor) if ev.actor else (payload.get("actor_label") or "").strip()
        fields |= {"actor", "actor_label"}
    if "source_correspondence_label" in payload:
        label = (payload.get("source_correspondence_label") or "").strip()
        ev.source_correspondence = scope.item_or_404(proceeding, label) if label else None
        fields.add("source_correspondence")
    if "proof_label" in payload:
        label = (payload.get("proof_label") or "").strip()
        ev.proof_version = _visible_version_for_item(proceeding, label)[0] if label else None
        fields.add("proof_version")

    if fields:
        ev.save(update_fields=sorted(fields))
    if "recipients" in payload:
        ev.recipients.all().delete()
        write_recipients(proceeding, ev, payload.get("recipients") or [], ev.event_date)
    return ev


@transaction.atomic
def delete_procedural_event(proceeding: Proceeding, family_id: int, event_id: int) -> None:
    family = _family(proceeding, family_id)
    _event(proceeding, family, event_id).delete()
