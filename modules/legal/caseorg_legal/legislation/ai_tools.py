"""AI tools over the imported legislation (federal and provincial). Offline: no network, ever.

The text is public law, so it is not case content; what the user wrote about it
for a case (SectionNote) is never returned. Results are the imported consolidation,
not the official version.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding

from . import services
from .models import Instrument, Jurisdiction

MAX_SEARCH = 10
MAX_SECTION_CHARS = 6000
MAX_ARG_CHARS = 200


def _err(message: str, code: str) -> dict:
    return {"error": message, "code": code}


def _size(raw, default: int = 5) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return default
    return max(1, min(MAX_SEARCH, n))


def _jurisdiction(args: dict) -> tuple[str, dict | None]:
    raw = str(args.get("jurisdiction") or "").strip().lower()
    if raw and raw not in Jurisdiction.values:
        return "", _err("jurisdiction must be one of ca, on, bc, ab", "bad_input")
    return raw, None


def search(args: dict, *, user, proceeding: Proceeding, run: dict) -> dict:
    query = str(args.get("query") or "").strip()[:MAX_ARG_CHARS]
    if not query:
        return _err("query is required", "bad_input")
    kind = str(args.get("kind") or "")
    if kind and kind not in Instrument.Kind.values:
        return _err("kind must be act or regulation", "bad_input")
    jurisdiction, bad = _jurisdiction(args)
    if bad:
        return bad
    found = services.search_sections(query, kind=kind, size=_size(args.get("size")), jurisdiction=jurisdiction)
    results = [{
        "jurisdiction": r["jurisdiction"],
        "instrument_code": r["instrument_code"],
        "instrument_kind": r["instrument_kind"],
        "instrument_title": r["instrument_title"],
        "label": r["label"],
        "heading": r["heading"],
        "repealed": r["repealed"],
        "missing_from_source": r["missing_from_source"],
        "snippet": "".join(seg["text"] for seg in r["snippet"])[:600],
    } for r in found["results"]]
    out = {"results": results, "total": found["total"], "source": "Imported consolidation (offline)"}
    if not Instrument.objects.filter(**({"jurisdiction": jurisdiction} if jurisdiction else {})).exists():
        out["message"] = ("No legislation has been imported yet for that jurisdiction; the user can import it on the "
                          "Legislation page." if jurisdiction else
                          "No legislation has been downloaded yet; the user can download it on the Legislation page.")
    return out


def read(args: dict, *, user, proceeding: Proceeding, run: dict) -> dict:
    code = str(args.get("instrument_code") or "").strip()[:MAX_ARG_CHARS]
    label = str(args.get("label") or "").strip()[:MAX_ARG_CHARS]
    if not code or not label:
        return _err("instrument_code and label are required", "bad_input")
    jurisdiction, bad = _jurisdiction(args)
    if bad:
        return bad
    section = services.find_section(code, label, jurisdiction=jurisdiction)
    if section is None:
        return _err("No such section in the imported legislation.", "not_found")
    text = section.text
    inst = section.instrument
    return {
        "jurisdiction": inst.jurisdiction,
        "instrument_code": inst.code,
        "instrument_kind": inst.kind,
        "instrument_title": inst.title,
        "citation": inst.citation,
        "label": section.label,
        "heading": section.heading,
        "path": section.path,
        "repealed": section.explicitly_repealed,
        "missing_from_source": section.missing_from_source,
        "text": text[:MAX_SECTION_CHARS],
        "truncated": len(text) > MAX_SECTION_CHARS,
        "consolidated_to": (inst.currency_date or inst.in_force_start).isoformat()
        if not section.missing_from_source and (inst.currency_date or inst.in_force_start) else None,
        "official_url": inst.official_url,
        "structured": inst.structured,
        "licence_note": services.licence_note(inst),
    }
