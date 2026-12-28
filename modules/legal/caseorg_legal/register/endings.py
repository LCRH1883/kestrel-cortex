"""Ways a court document stops being in force without a newer version, and versions that only add to another one.

A document ends when it is withdrawn, struck out, or replaced by another document, from the day of that event. A later
version, or an event that puts it back, brings it into force again. A supplement never replaces the version it adds to.
"""

from __future__ import annotations

from datetime import date

from .models import DocumentFamilyVersion, ProceduralEvent

Kind, Role = ProceduralEvent.Kind, DocumentFamilyVersion.Role

ENDS = frozenset({Kind.WITHDRAWN, Kind.STRUCK_OUT, Kind.REPLACED})
IN_PART = frozenset({Kind.STRUCK_IN_PART, Kind.AMENDED_ORALLY})  # changes the document has no new version for
AFTER_FILING = ENDS | IN_PART | {Kind.REINSTATED}  # never the day a version took effect
WORDS = {
    Kind.WITHDRAWN: "was withdrawn or discontinued", Kind.STRUCK_OUT: "was struck out",
    Kind.REPLACED: "was replaced by another document",
}


def version_date(version: DocumentFamilyVersion) -> date | None:
    """The day a version took effect: its own date, else its first dated event."""
    if version.meaningful_date is not None:
        return version.meaningful_date
    dates = [ev.event_date for ev in version.events.all()
             if ev.event_date is not None and ev.event_kind not in AFTER_FILING]
    return min(dates) if dates else None


def is_addition(version: DocumentFamilyVersion) -> bool:
    return version.role == Role.SUPPLEMENT and version.version_number > 1


def _concerns(event: ProceduralEvent, version, versions) -> bool:
    """Whether an event of the document is about this version, or about the document while this version was in force."""
    if event.family_version_id in (None, version.id):
        return True
    named = next((v for v in versions if v.id == event.family_version_id), None)
    if named is None:
        return True
    if is_addition(version) or is_addition(named) or named.role in (Role.PROPOSED, Role.DRAFT_LETTER):
        return False
    return named.version_number > version.version_number


def ending(version, versions, events, day: date | None = None) -> ProceduralEvent | None:
    """The event that ended the document while ``version`` was in force, up to ``day`` or up to now.

    An event without a date counts for now, and only when it names this version or none. For an earlier day it does not
    count, because the records don't say that it had already happened.
    """
    if version is None:
        return None
    started, found = version_date(version), None
    kinds = ENDS | {Kind.REINSTATED}
    rows = [ev for ev in events if ev.event_kind in kinds and _concerns(ev, version, versions)]
    for event in sorted(rows, key=lambda ev: (ev.event_date or date.max, ev.id or 0)):
        if event.event_date is None:
            if day is not None or event.family_version_id not in (None, version.id):
                continue
        elif (day is not None and event.event_date > day) or (started is not None and event.event_date < started):
            continue
        found = event if event.event_kind in ENDS else None
    return found


def in_part(version, events, *, before: date | None = None, day: date | None = None) -> list[ProceduralEvent]:
    """Oral amendments and partial strikings made while ``version`` was in force, which its wording doesn't show."""
    started = version_date(version)
    return [
        ev for ev in sorted(events, key=lambda ev: (ev.event_date or date.max, ev.id or 0))
        if ev.event_kind in IN_PART
        and (ev.family_version_id in (None, version.id) if ev.event_date is None else (
            (started is None or ev.event_date >= started) and (before is None or ev.event_date < before)
            and (day is None or ev.event_date <= day)))
    ]


def replacement(event: ProceduralEvent, visible_version_ids) -> dict | None:
    """The document that replaced this one, unless this case may not open any of its files."""
    other = event.replaced_by
    if other is None:
        return None
    files = list(other.versions.order_by().values_list("document_version_id", flat=True))
    if files and not any(pk is None or pk in visible_version_ids for pk in files):
        return None
    return {"id": other.id, "label": other.display_label}


def sentence(event: ProceduralEvent, replaced_by: str | None = None) -> str:
    """"was struck out on 2025-03-04"; ``replaced_by`` is the other document's name, when this case may see it."""
    words = f"was replaced by {replaced_by}" if replaced_by else WORDS[event.event_kind]
    return f"{words} on {event.event_date.isoformat()}" if event.event_date else f"{words} (no date recorded)"


def told(version, versions, events, visible_version_ids, day: date | None = None) -> dict | None:
    """Why the document is no longer in force, for a list or a detail screen, or None while it is."""
    event = ending(version, versions, events, day)
    if event is None:
        return None
    other = replacement(event, visible_version_ids)
    return {"kind": event.event_kind, "label": event.get_event_kind_display(), "text": sentence(event, other and other["label"]),
            "date": event.event_date.isoformat() if event.event_date else None, "replaced_by": other}
