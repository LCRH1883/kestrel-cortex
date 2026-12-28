"""The result rows search returns, built only from records already inside the scope."""

from __future__ import annotations

from django.db.models import Prefetch

from caseorg_core.cases import extensions
from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, Proceeding
from caseorg_core.citations.spreadsheets import cell_ranges, range_label
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.documents.reading import SECTION_READERS, reader_kind
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.extraction.models import SourceBlock

from .search_scope import Scope

ORIGIN_LABELS = {"ocr": "OCR text", "embedded": "", "mixed": "Embedded + OCR text", "transcription": "Transcription"}


# ------------------------------------------------------------------ paper locations, from a product (cases.extensions)


def binder_locations(proceeding: Proceeding, version: DocumentVersion, page: int | None) -> list[dict]:
    try:
        rows = extensions.placements_for(proceeding, version, page)
    except Exception:  # noqa: BLE001 - binder lookup must never break search
        return []
    return [_binder_chip(r) for r in rows]


def _binder_chip(r: dict) -> dict:
    keys = ("binder", "edition", "volume", "tab", "leaf", "printed_label", "frozen", "source_page", "passage")
    return {k: r.get(k) for k in keys if k in r}


def case_aliases(proceeding: Proceeding, item: EvidenceItem) -> list[str]:
    try:
        return [a.get("label") for a in extensions.aliases_for(proceeding, item) if a.get("label")]
    except Exception:  # noqa: BLE001
        return []


def add_paper_locations(sc: Scope, results: list[dict]) -> None:
    """Look up only the results on screen. A label can belong to more than one item."""
    rows = [(row, sc.passage_versions[row["key"]]) for row in results if row["kind"] == "evidence_passage"]
    if not rows:
        return
    try:
        found = extensions.search_locations(sc.proceeding, {(v.pk, r["page"]) for r, v in rows})
    except Exception:  # noqa: BLE001 - a failed product lookup must not break search or widen access
        found = {}
    for row, version in rows:
        if found is None:
            labels = case_aliases(sc.proceeding, version.evidence_item)
            locations = binder_locations(sc.proceeding, version, row["page"])
        else:
            labels, placements = found.get((version.pk, row["page"]), ([], []))
            locations = [_binder_chip(place) for place in placements]
        row.update(aliases=labels, case_label=labels[0] if labels else None, binder_locations=locations)


# ------------------------------------------------------------------ result builders


def reader_url(code: str, label: str, version: int, page: int | None) -> str:
    return f"/c/{code}/read/{label}?v={version}" + (f"&page={page}" if page else "")


def chat_url(code: str, label: str, version: int, seq: int, generation: int) -> str:
    return f"/c/{code}/chats/{label}?v={version}&gen={generation}&msg={seq}"


def passage_result(sc: Scope, block: SourceBlock, match: list[str], snippet: dict, span=None) -> dict:
    version = sc.versions[block.run.version_id]
    sc.passage_versions[f"block:{block.id}"] = version
    item = version.evidence_item
    code = sc.proceeding.code
    page = block.page if block.page is not None else block.page_hint
    locator = {"kind": "pdf_page", "page": page, "block_id": block.id, "run_id": block.run_id}
    if block.block_type == "sheet_row":
        locator.update(kind="sheet_row", block_key=block.block_key)
    elif block.page is None and reader_kind(version) in (*SECTION_READERS, "markdown", "html", "docx", "email"):
        # The page hint for a Word section is approximate. Its text has an exact location.
        locator.update(kind="section", block_key=block.block_key, label=" · ".join(block.heading_path) or "Reading text")
    if span:
        locator.update(start=span[0], end=span[1])
    out = {
        "kind": "evidence_passage",
        "key": f"block:{block.id}",
        "source_id": item.label,
        "label": item.label,
        "title": item.title,
        "area": item.area,
        "source_version": version.number,
        "version": version.number,
        "page": page,
        "origin": block.origin,
        "origin_label": ORIGIN_LABELS.get(block.origin, ""),
        "locator": locator,
        "match": match,
        "url": (chat_url(code, item.label, version.number, int(block.block_key[1:]), block.run.generation)
                if version.kind == DocumentVersion.Kind.CHAT and block.block_key.startswith("m")
                else reader_url(code, item.label, version.number, page)),
        **snippet,
    }
    if block.block_type == "sheet_row":
        # Offsets refer to the stored source, never to the shortened excerpt.
        ranges = cell_ranges(block, *span) if span else []
        if ranges:
            locator["ranges"] = ranges
            locator["label"] = range_label(block, ranges)
            out["url"] += "&cell=" + ranges[0].split(":")[0]
        else:
            locator["label"] = " · ".join(block.heading_path)
        out["url"] += f"&row={block.pk}"
    elif locator["kind"] == "section" and span:
        out["url"] += f"&hit={block.run_id}.{block.pk}.{span[0]}.{span[1]}"
    if span:
        out["quote"] = block.text[span[0]:span[1]]
    return out


def item_result(sc: Scope, item: EvidenceItem, match: list[str], page: int | None = None,
                version_no: int | None = None, extra: dict | None = None) -> dict:
    versions = sc.item_versions.get(item.id, [])
    if version_no is not None:
        versions = [v for v in versions if v.number == version_no] or versions
    latest = versions[-1] if versions else None
    return {
        "kind": "evidence_item",
        "key": f"item:{item.id}",
        "label": item.label,
        "title": item.title,
        "area": item.area,
        "version": latest.number if latest else None,
        "page": page,
        "filename": latest.original_name if latest else "",
        "match": match,
        "url": reader_url(sc.proceeding.code, item.label, latest.number, page) if latest else
        f"/c/{sc.proceeding.code}/evidence/{item.label}",
        "excerpt": item.title,
        "highlights": [],
        **(extra or {}),
    }


def binder_result(code: str, c: dict, interpretation: str | None = None, excerpt: str = "",
                  match: tuple[str, ...] = ("exact_label",)) -> dict:
    """A page of a paper binder, from the product's description of it (cases.extensions)."""
    label = c.get("label")
    return {
        "kind": "binder_location",
        "key": f"leaf:{c.get('leaf_id')}",
        "label": label,
        "title": c.get("title") or (c.get("leaf_kind") or "").capitalize(),
        "version": c.get("version"),
        "page": c.get("source_page"),
        "interpretation": c.get("interpretation") or interpretation,
        "binder_locations": [_binder_chip(c)],
        "aliases": c.get("aliases") or [],
        "claim_uses": c.get("claim_uses") or [],
        "excerpt": excerpt,
        "highlights": [],
        "match": list(match),
        "url": reader_url(code, label, c.get("version"), c.get("source_page")) if label else f"/c/{code}/binders",
    }


# ------------------------------------------------------------------ claims and pleadings


def _paragraph_prefetch():
    return Prefetch(
        "paragraph_links__paragraph",
        queryset=PleadingParagraph.objects.select_related("version__superseded_by"),
    )


def _paragraphs(p: Proceeding):
    return (
        PleadingParagraph.objects.filter(version__proceeding=p)
        .select_related("version__superseded_by")
        .prefetch_related("claim_links__claim")
        .order_by("version__filed_on", "version_id", "order")
    )


def claim_result(p: Proceeding, claim: ClaimIssue, match: list[str], snippet: dict | None = None) -> dict:
    paras = [l.paragraph for l in claim.paragraph_links.all()]
    current = [x for x in paras if x.version.is_current and x.version.author_id == claim.advanced_by_id]
    pleaded = current[0] if current else (paras[0] if paras else None)
    return {
        "kind": "claim",
        "key": f"claim:{claim.id}",
        "local_id": claim.local_id,
        "label": claim.local_id,
        "title": claim.title,
        "status": claim.status,
        "pleaded": pleaded.text if pleaded else "",
        "pleaded_at": f"{pleaded.version.get_doc_type_display()} ¶{pleaded.label}" if pleaded else None,
        "match": match,
        "url": f"/c/{p.code}/claims/{claim.local_id}",
        **(snippet or {"excerpt": pleaded.text if pleaded else claim.title, "highlights": []}),
    }


def paragraph_result(p: Proceeding, para: PleadingParagraph, match: list[str], snippet: dict) -> dict:
    claims = [l.claim for l in para.claim_links.all()]
    claim = claims[0] if claims else None
    return {
        "kind": "pleading_paragraph",
        "key": f"para:{para.id}",
        "label": f"¶{para.label}",
        "title": para.version.title,
        "doc_type": para.version.get_doc_type_display(),
        "filed_on": para.version.filed_on,
        "is_current": para.version.is_current,
        "claim_local_id": claim.local_id if claim else None,
        "match": match,
        "url": f"/c/{p.code}/claims/{claim.local_id}" if claim else f"/c/{p.code}",
        **snippet,
    }


def _draft_result(p: Proceeding, rev: WorkingRevision, match: list[str], snippet: dict) -> dict:
    doc = rev.document
    return {
        "kind": "draft",
        "key": f"draft:{doc.id}",
        "id": doc.id,
        "title": doc.title,
        "label": "Note" if doc.kind == WorkingDocument.Kind.NOTE else "Draft",
        "format": doc.format,
        "privacy": doc.privacy,
        "origin": doc.origin,
        **draft_services.source_state(rev),
        "head_revision": rev.number,
        "updated_at": doc.updated_at,
        "match": match,
        "url": f"/c/{p.code}/drafts/{doc.id}",
        **snippet,
    }
