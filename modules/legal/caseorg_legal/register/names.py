"""A court document's names, and how its drafts and version files are shown.

A document (``DocumentFamily``) is called by its current version's title: when "Notice of Civil Claim" is amended,
the document becomes "Amended Notice of Civil Claim" and the old title is kept as another name. Each version keeps
the title printed on it (``DocumentFamilyVersion.title``); ``display_label`` always follows the current one. The document can also have a short name ("NOCC") and other names it is known by;
search finds it by any of them.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Prefetch

from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from .models import DocumentDraft, DocumentFamily, VersionFile

MAX_NAMES = 20


def clean_names(names, title: str = "") -> list[str]:
    """Trimmed, de-duplicated (ignoring case), never the title itself."""
    out, seen = [], {title.strip().casefold()} if title else set()
    for raw in names or []:
        if not isinstance(raw, str):
            continue
        name = " ".join(raw.split())[:300]
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out[:MAX_NAMES]


def add_other_name(family: DocumentFamily, name: str) -> None:
    """Keep ``name`` among the document's other names (the caller saves ``other_names``)."""
    family.other_names = clean_names([*(family.other_names or []), name], family.display_label)


def follow_current(family: DocumentFamily) -> None:
    """Name the document after its current version (the old name is kept as another name)."""
    current = family.versions.filter(is_current=True).first() or family.versions.order_by("-version_number").first()
    title = (current.title if current else "").strip()
    if not title or title == family.display_label:
        return
    old = family.display_label
    family.display_label = title
    family.other_names = clean_names([*(family.other_names or []), old], title)
    family.save(update_fields=["display_label", "other_names", "updated_at"])


@transaction.atomic
def rename(family: DocumentFamily, payload: dict) -> DocumentFamily:
    """Change the title, short name and other names. The current version takes the new title too."""
    family = DocumentFamily.objects.select_for_update().get(id=family.id)
    fields = ["updated_at"]
    if "display_label" in payload:
        title = " ".join(str(payload.get("display_label") or "").split())[:300]
        if not title:
            raise ValueError("A document needs a title.")
        if title != family.display_label:
            old = family.display_label
            family.display_label = title
            fields.append("display_label")
            if payload.get("keep_old_name", True):
                add_other_name(family, old)
            family.versions.filter(is_current=True).update(title=title)
    if "short_name" in payload:
        family.short_name = " ".join(str(payload.get("short_name") or "").split())[:80]
        fields.append("short_name")
    if "other_names" in payload:
        if not isinstance(payload["other_names"], list):
            raise ValueError("other_names must be a list of names.")
        family.other_names = clean_names(payload["other_names"], family.display_label)
    else:
        family.other_names = clean_names(family.other_names, family.display_label)
    fields.append("other_names")
    family.save(update_fields=sorted(set(fields)))
    return family


def file_prefetches(proceeding) -> tuple[Prefetch, Prefetch]:
    """Load only permitted saves for all drafts and supporting files in a register page."""
    saves = Prefetch(
        "evidence_item__versions",
        queryset=scope.all_visible_versions(proceeding).order_by("number"),
        to_attr="visible_saves",
    )
    items = scope.visible_items(proceeding)
    drafts = (
        DocumentDraft.objects.filter(evidence_item__in=items)
        .select_related("evidence_item", "beside_version")
        .prefetch_related(saves)
    )
    files = (
        VersionFile.objects.filter(evidence_item__in=items)
        .select_related("evidence_item")
        .prefetch_related(saves)
    )
    return (
        Prefetch("drafts", queryset=drafts, to_attr="visible_drafts"),
        Prefetch("versions__files", queryset=files, to_attr="visible_files"),
    )


def _item_file(item: EvidenceItem) -> dict:
    versions = item.visible_saves
    latest = versions[-1] if versions else None
    return {
        "label": item.label,
        "version": latest.number if latest else None,
        "original_name": latest.original_name if latest else "",
        "kind": latest.kind if latest else None,
        "saves": len(versions),
        "updated_at": latest.created_at.isoformat() if latest else None,
    }


def drafts_for(family: DocumentFamily) -> list[dict]:
    """Drafts whose file this case may see and that are not in the Trash."""
    return [
        {
            "id": d.id,
            "title": d.title,
            "note": d.note,
            "beside_version_id": d.beside_version_id,
            "beside_version_number": d.beside_version.version_number if d.beside_version_id else None,
            "file": _item_file(d.evidence_item),
            "created_at": d.created_at.isoformat(),
        }
        for d in family.visible_drafts
    ]


def files_for(versions) -> list[dict]:
    """Every version's other files (Word source, blackline, filed copy…) this case may see."""
    return [
        {
            "id": f.id,
            "version_id": f.family_version_id,
            "kind": f.kind,
            "kind_label": f.get_kind_display(),
            "note": f.note,
            "file": _item_file(f.evidence_item),
        }
        for version in versions
        for f in version.visible_files
    ]
