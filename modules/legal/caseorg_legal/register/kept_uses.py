"""For ``documents.kept_uses``: court register entries of a case whose file is a version of the item.

A filed or received court document keeps its file when use of the item in the case is withdrawn; it is listed so
the user knows, never changed. The court's copies (filed or stamped) of a version on the record keep theirs too.
"""

from __future__ import annotations

from .models import DocumentFamilyVersion, ProceduralEvent, VersionFile

# A version on the court record: filed, served, entered or pronounced. It keeps its file for good.
ON_RECORD = {"filed", "served", "entered", "pronounced"}


def is_on_record(dfv: DocumentFamilyVersion) -> bool:
    if dfv.meaningful_date is not None and dfv.date_kind in ON_RECORD:
        return True
    if "events" in getattr(dfv, "_prefetched_objects_cache", {}):  # the Documents list has read them all at once
        return any(e.event_kind in ON_RECORD for e in dfv.events.all())
    return ProceduralEvent.objects.filter(family_version=dfv, event_kind__in=ON_RECORD).exists()


def _on_record_ids(entries) -> set[int]:
    return set(
        ProceduralEvent.objects.filter(family_version__in=entries, event_kind__in=ON_RECORD)
        .values_list("family_version_id", flat=True)
    )


def kept_uses(proceeding, item) -> list[dict]:
    entries = (
        DocumentFamilyVersion.objects.filter(family__proceeding=proceeding, document_version__evidence_item=item)
        .select_related("family").order_by("family__display_label", "version_number")
    )
    on_record_ids = _on_record_ids(entries)
    out = []
    for e in entries:
        label = f"{e.family.display_label} v{e.version_number}"
        when = f" ({e.get_date_kind_display().lower()} {e.meaningful_date})" if e.meaningful_date else ""
        on_record = e.id in on_record_ids or (e.meaningful_date is not None and e.date_kind in ON_RECORD)
        out.append({"kind": "register_entry", "label": label, "blocks_delete": on_record,
                    "detail": f"Court register entry {label}{when} keeps its file {item.label} as it is."})
    copies = (
        VersionFile.objects.filter(family_version__family__proceeding=proceeding, evidence_item=item,
                                   kind__in=VersionFile.COURT_COPIES)
        .select_related("family_version__family")
    )
    for f in copies:
        dfv = f.family_version
        if not is_on_record(dfv):
            continue
        label = f"{dfv.family.display_label} v{dfv.version_number}"
        out.append({"kind": "register_court_copy", "label": label, "blocks_delete": True,
                    "detail": f"{item.label} is the {f.get_kind_display().lower()} of {label}, which is on the "
                              "court record."})
    return out
