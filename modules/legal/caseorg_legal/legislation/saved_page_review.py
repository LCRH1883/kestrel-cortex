"""Read-only comparison of a saved page with the local legislation library."""

from __future__ import annotations

import hashlib
import json

from .importer import SECTION_FIELDS
from .models import Instrument, Section, SectionNote, SectionUse
from .provincial_parsers import Upload

# The importer stores the SHA of the exact section text. Avoid loading every old
# section's text just to compare it with the newly parsed version.
COMPARE = ("label", *(field for field in SECTION_FIELDS if field != "text"))
MAX_LABELS = 8


def _sample(section) -> dict:
    text = " ".join(section.text.split())
    return {"label": section.label, "heading": section.heading[:160],
            "excerpt": text[:200] + ("…" if len(text) > 200 else "")}


def review_page(upload: Upload, *, existing: Instrument | None, jurisdiction: str, official_url: str,
                filename: str, data: bytes, lock: bool) -> dict:
    """Bind confirmation to both sides of the comparison, including any protected removals."""
    parsed = upload.parsed
    proposed = {s.label: tuple(getattr(s, field) for field in COMPARE) for s in parsed.sections}
    current = {}
    protected = set()
    version = None
    if existing:
        version = (existing.id, existing.updated_at.isoformat(), existing.title, existing.citation)
        rows = Section.objects.filter(instrument=existing).order_by("order", "id")
        if lock:
            rows = rows.select_for_update()
        current = {row[0]: row for row in rows.values_list(*COMPARE)}
        # No case IDs, notes, propositions or individual pin details belong in the shared library.
        for model in (SectionUse, SectionNote):
            protected.update(model.objects.filter(section__instrument=existing)
                             .order_by().values_list("section__label", flat=True))

    changed = [label for label, new in proposed.items() if label in current and current[label] != new]
    missing = [label for label in current if label not in proposed]
    kept = len(protected.intersection(missing))
    stats = {"created": len(proposed.keys() - current.keys()), "updated": len(changed),
             "deleted": len(missing) - kept, "kept": kept}
    identity = (jurisdiction, parsed.kind, parsed.short_title, parsed.citation, official_url, filename,
                hashlib.sha256(data).hexdigest(), upload.detected, version, current, proposed, sorted(protected))
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

    # Sample changes first, then the beginning and end of the document.
    indices = {s.label: i for i, s in enumerate(parsed.sections)}
    sample_indices = dict.fromkeys([*(indices[label] for label in changed[:2]), 0, len(indices) - 1])
    return {
        "preview_key": key, "existing_id": existing.id if existing else None,
        "previous_title": existing.title if existing else "", "detected": upload.detected,
        "structured": upload.structured, "section_count": len(proposed), "stats": stats,
        "protected_updates": len(protected.intersection(changed)),
        "changed_labels": changed[:MAX_LABELS], "missing_labels": missing[:MAX_LABELS],
        "samples": [_sample(parsed.sections[i]) for i in sample_indices],
    }
