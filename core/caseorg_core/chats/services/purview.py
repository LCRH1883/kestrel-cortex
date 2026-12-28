"""Importing a whole Purview eDiscovery export folder from the import drive.

Each chat transcript (.html that parsers/teams recognises) becomes its own chat evidence item through the
normal chat import, so its parse is queued as usual. Any other HTML file (meeting items and similar layouts)
is kept as an ordinary evidence item and listed as "not a chat transcript". The Items CSV gives each chat its
custody facts and conversation grouping (ChatSource.stats["purview"]) and names the items Purview itself
could not retrieve, which are returned as known gaps.

Running it again is safe: every file's request id is made from where it goes, its place in the export and
its bytes, so a file already stored replays instead of becoming a second item. Files are read in pages
(offset, limit) so a large export never depends on one long request.
"""

from __future__ import annotations

import hashlib

from django.db import transaction

from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.vault import UploadTooLarge

from ..models import ChatSource
from ..parsers import teams
from . import imports
from . import purview_manifest as pm

PROFILE_KEY = "teams-purview"
STATS_KEY = "purview"
NOT_A_TRANSCRIPT = "not a chat transcript"
HEAD_BYTES = 512 * 1024
PAGE_DEFAULT = 100
PAGE_MAX = 500
GAPS_MAX = 5000


def request_id(proceeding, relative: str, sha256: str) -> str:
    where = proceeding.code if proceeding is not None else ""
    return "pv-" + hashlib.sha256(f"{where}\0{relative}\0{sha256}".encode()).hexdigest()[:48]


def _read_head_and_hash(stream) -> tuple[bytes, str]:
    digest = hashlib.sha256()
    head = b""
    while chunk := stream.read(1024 * 1024):
        if len(head) < HEAD_BYTES:
            head += chunk[:HEAD_BYTES - len(head)]
        digest.update(chunk)
    stream.seek(0)
    return head, digest.hexdigest()


def _facts(lay: pm.Layout, manifest: pm.Manifest, f: pm.ExportFile, sha256: str,
           row: pm.Row | None) -> dict:
    facts = row.facts if row else {}
    return {
        "export_name": lay.export_name, "export_date": lay.export_date, "export_folder": lay.folder.name,
        "file": f.relative, "sha256": sha256,
        "custodian": facts.get("custodian") or f.custodian, "mailbox_folder": f.custodian,
        "thread_id": facts.get("thread_id", ""), "conversation_name": facts.get("conversation_name", ""),
        "participants": facts.get("participants", ""), "item_status": facts.get("status", ""),
        "in_report": row is not None, "report": row.report if row else "", "report_row": row.number if row else None,
        "reports": manifest.files,
    }


def _entry(f: pm.ExportFile, result, visible: bool, facts: dict) -> dict:
    item = result.version.evidence_item
    return {
        "file": f.relative, "name": f.path.name, "status": "replayed" if result.replayed else "imported",
        "label": item.label if visible else None, "title": item.title if visible else "",
        "custodian": facts["custodian"], "conversation_name": facts["conversation_name"],
        "thread_id": facts["thread_id"], "in_report": facts["in_report"],
        "duplicate_of": result.duplicate_of, "duplicate_elsewhere": result.duplicate_elsewhere,
    }


def _import_one(*, user, proceeding, meta: ImportMeta, lay, manifest, f: pm.ExportFile,
                row: pm.Row | None) -> tuple[str, dict]:
    """Store one HTML file. Returns ("chats" | "kept", entry)."""
    with imports.open_regular(f.path) as stream:
        head, sha256 = _read_head_and_hash(stream)
        rid = request_id(proceeding, f.relative, sha256)
        facts = _facts(lay, manifest, f, sha256, row)
        translation = f.path.name.lower().endswith(("_trans.html", "_trans.htm"))
        if not translation and teams.looks_like_transcript(head):
            with transaction.atomic():
                out = imports.import_stream(
                    user=user, stream=stream, filename=f.path.name, proceeding=proceeding, request_id=rid, meta=meta,
                    chat=imports.ChatSettings(timezone="UTC", profile_key=PROFILE_KEY),
                    max_bytes=imports.PATH_IMPORT_MAX_BYTES,
                )
                if out.source is not None and not out.result.replayed:
                    # Written once, with the original; a parse keeps this key (services/parse.py).
                    source = ChatSource.objects.select_for_update().get(id=out.source.id)
                    source.stats = {**(source.stats or {}), STATS_KEY: facts}
                    source.save(update_fields=["stats", "updated_at"])
            entry = _entry(f, out.result, out.label_visible, facts)
            if out.source is not None:
                entry["title"] = out.source.title
            return "chats", entry
        result = import_file(
            user=user, stream=stream, filename=f.path.name, proceeding=proceeding, request_id=rid, meta=meta,
            fallback_kind=DocumentVersion.Kind.OTHER, max_bytes=imports.PATH_IMPORT_MAX_BYTES,
        )
        visible = not result.replayed or imports._visible_here(result, proceeding)
        return "kept", {**_entry(f, result, visible, facts), "reason": "Possible translation — review in Translation" if translation else NOT_A_TRANSCRIPT}


def import_export(*, user, raw_path: str, proceeding, meta: ImportMeta, offset: int = 0,
                  limit: int = PAGE_DEFAULT) -> dict:
    folder = imports.resolve_import_path(raw_path)
    if not folder.is_dir() or not pm.is_export(folder):
        raise imports.ImportPathError("That folder is not a Purview export (it needs a Reports-… folder with an "
                                      "Items CSV and transcripts under Items…_files)")
    try:
        lay = pm.layout(folder)
        manifest = pm.read_manifest(lay.manifests, imports.open_regular)
    except pm.ManifestError as exc:
        raise imports.ImportPathError(str(exc)) from exc
    limit = max(1, min(limit, PAGE_MAX))
    matched = manifest.match_files(lay.html)
    page = lay.html[offset:offset + limit]
    out = {"chats": [], "kept": [], "failed": []}
    for f in page:
        try:
            group, entry = _import_one(user=user, proceeding=proceeding, meta=meta, lay=lay, manifest=manifest,
                                       f=f, row=matched.get(f.relative))
            out[group].append(entry)
        except (imports.ImportPathError, UnsupportedFile, UploadTooLarge, OSError) as exc:
            out["failed"].append({"file": f.relative, "name": f.path.name, "error": str(exc) or "Could not be read"})
    end = offset + len(page)
    gaps = manifest.gaps()
    return {
        "export": {"folder": folder.name, "name": lay.export_name, "date": lay.export_date,
                   "reports": manifest.files, "columns_missing": manifest.missing},
        "total": len(lay.html), "offset": offset, "next_offset": end if end < len(lay.html) else None,
        **out,
        "gaps": gaps[:GAPS_MAX], "gap_count": len(gaps),
        "other_files": lay.other_files,
    }
