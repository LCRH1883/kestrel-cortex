"""Disconnected hearing pack exporter.

Builds a deterministic, verifiable, self-contained ZIP archive from a frozen
BinderEdition, enforcing live access policy (`review.policy.decide`) on every
included item at export time.

Archive layout:
    manifest.json                SHA-256 + byte-size inventory of every pack file
    verify_pack.py               Zero-dependency offline integrity verifier
    open_reader.py               Zero-dependency localhost reader (http.server + sqlite3)
    reader/index.html            Self-contained offline UI (lookup, FTS5 search, PDF viewer)
    index.json                   Structured binder map (volumes, tabs, leaves, documents)
    search.sqlite                Read-only SQLite FTS5 index of included pages only
    reverse_index.html           Printable reverse index (Volume -> Tab -> Leaf -> Source)
    reverse_index.pdf            Offline PDF reverse index rendered via fpdf2 + DejaVuSans
    documents/<label>-v<n>.pdf   Display PDFs (OCR/fixed rendition or original vault blob)
    analysis/<EX id>/<file>      Optional frozen analysis exports: PDF, HTML, SVG diagrams, snapshot.json
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone

from django.utils import timezone

from caseorg_core import audit
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.pdf_sharing import UnsafePdf, blank_excluded_pages
from caseorg_core.review import policy
from caseorg_legal.production import services as production_services
from caseorg_legal.production.sharing import prepare_pdf_copy, prepare_version

from . import services
from .models import Audience, BinderEdition, BinderLeaf

# Moved to modules of their own; still imported from here.
from .pack_common import (  # noqa: F401
    PACK_INDEX_FORMAT,
    PACK_MANIFEST_FORMAT,
    ExportError,
    ExportPolicyError,
    ExportValidationError,
    _json_bytes,
    _sha256_bytes,
    _slug,
)
from .pack_documents import _build_search_sqlite, _display_pdf_bytes, _extract_page_texts  # noqa: F401
from .pack_reverse_index import (  # noqa: F401
    STAMP_PRIVATE,
    STAMP_SHAREABLE,
    _ReverseIndexPDF,
    _render_reverse_index_html,
    _render_reverse_index_pdf,
    _safe_pdf_text,
)
from .pack_scripts import OPEN_READER_PY, VERIFY_PACK_PY  # noqa: F401
from .pack_reader_page import READER_INDEX_HTML  # noqa: F401
from .pack_analysis import (  # noqa: F401
    _SNAPSHOT_REF,
    ANALYSIS_KIND_LABELS,
    _analysis_fts_rows,
    _analysis_pack_files,
    _analysis_source_blocks,
    _resolve_analysis_snapshots,
)


@dataclass(frozen=True)
class ExportResult:
    filename: str
    content: bytes
    manifest_sha256: str
    edition_manifest_sha256: str
    audience: str
    file_count: int


def build_hearing_pack(
    edition: BinderEdition,
    user,
    *,
    audience: str = Audience.PRIVATE,
    analysis_snapshots: list | None = None,
) -> ExportResult:
    """Validate policy and build a deterministic Disconnected Hearing Pack ZIP.

    ``analysis_snapshots`` (optional): READY analysis exports (GraphSnapshot ids or EX ids) of the same
    proceeding to carry under ``analysis/<EX id>/``; a private export is refused for a shareable pack.
    """
    if not edition.is_frozen:
        raise ExportValidationError("Only a frozen binder edition may be exported as a hearing pack.")

    audience = (audience or Audience.PRIVATE).strip().lower()
    if audience not in (Audience.PRIVATE, Audience.SHAREABLE):
        raise ExportValidationError("Audience must be 'private' or 'shareable'.")

    proceeding = edition.binder.proceeding
    binder = edition.binder
    is_private = audience == Audience.PRIVATE
    destination = policy.EXPORT_PRIVATE if is_private else policy.EXPORT_SHARED
    snapshots = _resolve_analysis_snapshots(proceeding, edition, analysis_snapshots, audience)

    leaves = list(
        edition.leaves.select_related("version__evidence_item", "version__blob")
        .order_by("volume", "leaf")
    )
    placements = list(
        edition.placements.select_related("version__evidence_item").order_by("id")
    )

    # Collect every unique DocumentVersion placed in this frozen edition.
    versions_by_id: dict[int, DocumentVersion] = {}
    pages_by_version: dict[int, set[int]] = {}
    for leaf in leaves:
        if leaf.kind == BinderLeaf.Kind.SOURCE and leaf.version is not None:
            versions_by_id[leaf.version_id] = leaf.version
            if leaf.source_page is not None:
                pages_by_version.setdefault(leaf.version_id, set()).add(leaf.source_page)
    for p in placements:
        if p.version is not None:
            versions_by_id.setdefault(p.version_id, p.version)

    ordered_versions = sorted(
        versions_by_id.values(),
        key=lambda v: (v.evidence_item.label, v.number, v.id),
    )

    # Recheck live policy for EVERY EvidenceItem / DocumentVersion at export time.
    blocked: list[dict] = []
    for version in ordered_versions:
        item = version.evidence_item
        decision = policy.decide(
            user,
            proceeding,
            item=item,
            version=version,
            destination=destination,
        )
        if not decision.allowed:
            blocked.append(
                {
                    "label": item.label,
                    "version": version.number,
                    "reason_code": decision.reason_code,
                    "reason": policy.FLAG_LABELS.get(decision.reason_code, decision.reason_code),
                    "flags": list(decision.flags),
                }
            )

    blocked.extend(_analysis_source_blocks(proceeding, user, snapshots, destination))

    if blocked:
        labels = ", ".join(f"{b['label']} v{b['version']} ({b['reason_code']})" for b in blocked)
        raise ExportPolicyError(
            f"Export refused by access policy for {audience} pack: {labels}.",
            blocked_items=blocked,
        )

    # Aliases (only label strings, never CaseAlias.notes in shareable packs).
    alias_map = services._alias_map(proceeding)

    # Assemble PDFs and per-page extracted text ONLY for included pages.
    pack_files: dict[str, bytes] = {}
    pdf_path_for_version: dict[int, str] = {}
    page_texts_by_version: dict[int, dict[int, str]] = {}
    documents_index: list[dict] = []

    for version in ordered_versions:
        item = version.evidence_item
        included_pages = sorted(pages_by_version.get(version.id, set()))
        rel_pdf = f"documents/{_slug(item.label)}-v{version.number}.pdf"
        try:
            pdf_bytes, exact_version, ocr_rendition = _display_pdf_bytes(
                version, original_only=not is_private and production_services.redaction_confirmed(version)
            )
            if not is_private:
                pdf_bytes = prepare_version(
                    user, proceeding, version, pdf_bytes, is_pdf=True, exact_version=exact_version,
                    ocr_rendition=ocr_rendition,
                )
                pdf_bytes = blank_excluded_pages(pdf_bytes, set(included_pages))
        except (OSError, UnsafePdf) as exc:
            reason = str(exc) if isinstance(exc, UnsafePdf) else "The stored PDF could not be read."
            raise ExportValidationError(f"{item.label} v{version.number} could not be exported. {reason}") from exc
        pack_files[rel_pdf] = pdf_bytes
        pdf_path_for_version[version.id] = rel_pdf

        page_texts_by_version[version.id] = _extract_page_texts(
            version, set(included_pages), pdf_bytes, from_pdf=not is_private
        )
        documents_index.append(
            {
                "label": item.label,
                "version": version.number,
                "title": item.title,
                "aliases": sorted(alias_map.get(item.pk, [])),
                "pdf": rel_pdf,
                "pages_included": included_pages,
            }
        )

    # Build index.json entries and FTS5 rows.
    leaf_entries: list[dict] = []
    fts_rows: list[dict] = []
    volumes_map: dict[int, dict[str, list[dict]]] = {}

    for leaf in leaves:
        version = leaf.version if leaf.kind == BinderLeaf.Kind.SOURCE else None
        item = version.evidence_item if version is not None else None
        item_aliases = sorted(alias_map.get(item.pk, [])) if item is not None else []

        entry: dict = {
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "label": item.label if item is not None else None,
            "version": version.number if version is not None else None,
            "title": (
                item.title
                if item is not None
                else {"cover": "Cover / tab sheet", "insert": "Inserted sheet", "blank": "Blank leaf"}.get(
                    leaf.kind, ""
                )
            ),
            "aliases": item_aliases,
            "pdf": pdf_path_for_version.get(version.id) if version is not None else None,
            "source_page": leaf.source_page if version is not None else None,
        }

        claims_list: list[dict] = []
        if is_private:
            if leaf.note:
                entry["note"] = leaf.note
            if version is not None:
                raw_uses = services._claim_uses(proceeding, version, leaf.source_page)
                for u in raw_uses:
                    cid = u.get("local_id") or u.get("claim") or ""
                    ctitle = u.get("title") or ""
                    if cid or ctitle:
                        claims_list.append({"id": cid, "title": ctitle})
                if claims_list:
                    entry["claims"] = claims_list

        leaf_entries.append(entry)
        volumes_map.setdefault(leaf.volume, {}).setdefault(leaf.tab, []).append(entry)

        # Populate search.sqlite rows strictly respecting audience.
        if version is not None and leaf.source_page is not None:
            page_text = page_texts_by_version.get(version.id, {}).get(leaf.source_page, "")
            parts = [page_text] if page_text else []
            if is_private:
                if leaf.note:
                    parts.append(leaf.note)
                for c in claims_list:
                    parts.append(f"{c['id']} {c['title']}".strip())
            fts_rows.append(
                {
                    "label": item.label,
                    "title": item.title,
                    "tab": leaf.tab,
                    "leaf": leaf.leaf,
                    "printed_label": leaf.printed_label,
                    "page": leaf.source_page,
                    "text": "\n".join(parts),
                }
            )
        elif is_private and leaf.note:
            fts_rows.append(
                {
                    "label": "",
                    "title": entry["title"],
                    "tab": leaf.tab,
                    "leaf": leaf.leaf,
                    "printed_label": leaf.printed_label,
                    "page": None,
                    "text": leaf.note,
                }
            )

    analysis_index: list[dict] = []
    for snap in snapshots:
        files = _analysis_pack_files(snap)
        entries = []
        for name, (media_type, content) in sorted(files.items()):
            rel = f"analysis/{snap.local_id}/{name}"
            if not is_private and (media_type == "application/pdf" or name.lower().endswith(".pdf")):
                try:
                    content = prepare_pdf_copy(content, prepared_at=snap.frozen_at)
                except UnsafePdf as exc:
                    raise ExportValidationError(f"Analysis export {snap.local_id} could not be shared. {exc}") from exc
            pack_files[rel] = content
            entries.append({"name": name, "path": rel, "media_type": media_type,
                            "sha256": _sha256_bytes(content), "bytes": len(content)})
        main = next((e["path"] for e in entries if e["name"].endswith(".pdf")), entries[0]["path"] if entries else None)
        ed_label = None
        if snap.binder_edition_id is not None:
            ed_label = ((snap.data or {}).get("binder_edition") or {}).get("label") or f"Edition {edition.number}"
        analysis_index.append({
            "local_id": snap.local_id,
            "title": snap.title,
            "kind": snap.kind,
            "kind_label": ANALYSIS_KIND_LABELS.get(snap.kind, snap.kind),
            "audience": snap.audience,
            "audience_label": "Shareable court edition" if snap.audience == "shareable" else "Private work product",
            "frozen_at": snap.frozen_at.astimezone(dt_timezone.utc).isoformat() if snap.frozen_at else None,
            "binder_edition": ed_label,
            "data_sha256": snap.data_sha256,
            "manifest_sha256": snap.manifest_sha256,
            "main": main,
            "files": entries,
        })
        fts_rows.extend(_analysis_fts_rows(snap, is_private=is_private))

    volumes_list = [
        {
            "volume": vol,
            "tabs": [{"tab": tab, "leaves": tab_leaves} for tab, tab_leaves in tabs.items()],
        }
        for vol, tabs in sorted(volumes_map.items())
    ]

    binder_meta: dict = {
        "id": binder.id,
        "title": binder.title,
        "hearing": binder.hearing,
        "audience": binder.audience,
    }
    if is_private and binder.purpose:
        binder_meta["purpose"] = binder.purpose

    index_data = {
        "format": PACK_INDEX_FORMAT,
        "audience": audience,
        "proceeding": {
            "code": proceeding.code,
            "title": proceeding.title,
            "court_file_number": proceeding.court_file_number,
        },
        "binder": binder_meta,
        "edition": {
            "id": edition.id,
            "number": edition.number,
            "frozen_at": edition.frozen_at.isoformat() if edition.frozen_at else None,
            "manifest_sha256": edition.manifest_sha256,
        },
        "documents": documents_index,
        "volumes": volumes_list,
        "leaves": leaf_entries,
        "analysis": analysis_index,
    }

    pack_files["index.json"] = _json_bytes(index_data)
    pack_files["search.sqlite"] = _build_search_sqlite(fts_rows, audience=audience)
    pack_files["reverse_index.html"] = _render_reverse_index_html(index_data, audience=audience)
    pack_files["reverse_index.pdf"] = _render_reverse_index_pdf(index_data, audience=audience)
    pack_files["reader/index.html"] = READER_INDEX_HTML.encode("utf-8")
    pack_files["open_reader.py"] = OPEN_READER_PY.encode("utf-8")
    pack_files["verify_pack.py"] = VERIFY_PACK_PY.encode("utf-8")

    exported_at = timezone.now().astimezone(dt_timezone.utc).isoformat()
    files_inventory = {
        rel_path: {"sha256": _sha256_bytes(data), "bytes": len(data)}
        for rel_path, data in sorted(pack_files.items())
    }
    manifest_data = {
        "format": PACK_MANIFEST_FORMAT,
        "proceeding": index_data["proceeding"],
        "binder": binder_meta,
        "edition": edition.number,
        "edition_id": edition.id,
        "audience": audience,
        "exported_at": exported_at,
        "edition_manifest_sha256": edition.manifest_sha256,
        "files": files_inventory,
    }
    if analysis_index:
        manifest_data["analysis_exports"] = [a["local_id"] for a in analysis_index]
    manifest_bytes = _json_bytes(manifest_data)
    pack_manifest_sha256 = _sha256_bytes(manifest_bytes)
    pack_files["manifest.json"] = manifest_bytes

    # Deterministic ZIP archive
    ts = edition.frozen_at.astimezone(dt_timezone.utc) if edition.frozen_at else datetime(2026, 1, 1, tzinfo=dt_timezone.utc)
    zip_dt = (max(1980, ts.year), ts.month, ts.day, ts.hour, ts.minute, ts.second)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path in sorted(pack_files.keys()):
            info = zipfile.ZipInfo(filename=rel_path, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if rel_path.endswith(".py") else 0o644
            info.external_attr = mode << 16
            zf.writestr(info, pack_files[rel_path])

    filename = f"hearing-pack-{_slug(proceeding.code)}-ed{edition.number}-{audience}.zip"
    audit.record(user, services.AUDIT_HEARING_PACK,
                 target=("binder edition", edition.id, f"{edition.binder.title} ed. {edition.number}"),
                 proceeding=proceeding,
                 detail={"audience": audience, "filename": filename, "files": len(pack_files),
                         "manifest_sha256": pack_manifest_sha256,
                         "analysis_exports": len(snapshots)})
    return ExportResult(
        filename=filename,
        content=buf.getvalue(),
        manifest_sha256=pack_manifest_sha256,
        edition_manifest_sha256=edition.manifest_sha256,
        audience=audience,
        file_count=len(pack_files),
    )
