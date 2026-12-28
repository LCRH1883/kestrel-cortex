"""Production exports: the shared production folder and the user's private log. Two outputs, never one archive.

(a) Production folder (``build_folder``), for the other side. A deterministic ZIP laid out like a hearing pack
    (same ``manifest.json`` inventory and the same ``verify_pack.py`` from binders.export):

        documents/P-0001.pdf     PDF copies, the production number stamped on every page
        documents/P-0002.xlsx    originals, byte for byte, named by number
        index.csv, index.pdf     number, file, format, pages, document date, SHA-256
        production.json          the same list as data, with numbers withdrawn since the last edition
        manifest.json            SHA-256 and size of every file;  verify_pack.py checks them offline

    It never holds evidence labels, titles, notes, tags, private reasons, other-case labels, AI text or search
    indexes. Every document is checked again against the access policy (shared export) before it is written, and
    the finished archive is read back by ``leaks.check``; any finding refuses the whole folder.

(b) Private log (``build_private_log``), for the user only, stamped PRIVATE: which evidence version each
    production number is, why it could be produced (the approved shareable use), warnings at export time, and what
    was withdrawn. It also carries the frozen edition manifest and its SHA-256.

Both write the bytes of the frozen record: a PDF copy is the exact file whose fingerprint the manifest holds, not
whatever copy is newest now.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone as dt_timezone
from pathlib import PurePosixPath

from fpdf import FPDF

from caseorg_core import audit
from caseorg_core.documents import volumes
from caseorg_core.documents.models import Blob, DocumentVersion, UseGrant
from caseorg_core.extraction.models import Rendition
from caseorg_core.extraction.pdf_sharing import UnsafePdf
from caseorg_core.platform.fonts import font_path
from caseorg_core.review import policy
from caseorg_legal.binders.export import STAMP_PRIVATE, VERIFY_PACK_PY

from . import leaks, preflight, services, sharing
from .models import Format, ProductionEdition, ProductionEntry
from .stamp import StampError, stamp_pdf

FOLDER_FORMAT = "cortex.production-folder/1"
PRIVATE_FORMAT = "cortex.production-private-log/1"
AUDIT_FOLDER_EXPORTED = "production.folder_exported"
AUDIT_PRIVATE_LOG_EXPORTED = "production.private_log_exported"

INDEX_COLUMNS = ["Production number", "File", "Format", "Pages", "Document date", "SHA-256"]
PRIVATE_COLUMNS = ["Production number", "Evidence label", "Version", "Title", "Format", "Pages",
                   "Why it could be produced", "Checks at export"]
NATIVE_EXT = {DocumentVersion.Kind.PDF: ".pdf", DocumentVersion.Kind.DOCX: ".docx", DocumentVersion.Kind.XLSX:
              ".xlsx", DocumentVersion.Kind.CSV: ".csv", DocumentVersion.Kind.HTML: ".html",
              DocumentVersion.Kind.MARKDOWN: ".md", DocumentVersion.Kind.EMAIL: ".eml"}


class ExportError(services.ProductionError):
    """The export can't be made; the message is one plain sentence (or a few) for the user."""


class LeakFound(ExportError):
    """The finished production folder held something private. Nothing was handed out."""

    def __init__(self, findings: list[dict]):
        self.findings = findings
        super().__init__("The production folder was not made, because it would have contained private "
                         "information: " + " ".join(f["message"] for f in findings[:5]))


class PolicyBlocked(ExportError):
    def __init__(self, blocked: list[dict]):
        self.blocked = blocked
        super().__init__(" ".join(b["message"] for b in blocked))


@dataclass(frozen=True)
class ExportResult:
    filename: str
    content: bytes
    manifest_sha256: str
    file_count: int
    documents: dict = field(default_factory=dict)


# ------------------------------------------------------------------ shared helpers


def _json_bytes(obj) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip()).strip("-") or "production"


def _zip(files: dict[str, bytes], frozen_at, fmt: str) -> tuple[bytes, str]:
    """Deterministic ZIP with manifest.json and verify_pack.py, as binders.export writes hearing packs."""
    members = dict(files)
    members["verify_pack.py"] = VERIFY_PACK_PY.encode("utf-8")
    inventory = {name: {"sha256": _sha(data), "bytes": len(data)} for name, data in sorted(members.items())}
    manifest = _json_bytes({"format": fmt, "files": inventory})
    members["manifest.json"] = manifest
    ts = (frozen_at or datetime(2026, 1, 1, tzinfo=dt_timezone.utc)).astimezone(dt_timezone.utc)
    zip_dt = (max(1980, ts.year), ts.month, ts.day, ts.hour, ts.minute, ts.second)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(members):
            info = zipfile.ZipInfo(filename=name, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".py") else 0o644) << 16
            info.create_system = 3
            zf.writestr(info, members[name])
    return buf.getvalue(), _sha(manifest)


def _frozen(edition: ProductionEdition) -> ProductionEdition:
    edition = (ProductionEdition.objects.select_related("production__proceeding")
               .get(pk=edition.pk))
    if not edition.is_frozen:
        raise ExportError("Only a frozen edition can be exported. Freeze it first.")
    return edition


def _entries(edition: ProductionEdition) -> list[tuple[dict, ProductionEntry]]:
    """The frozen manifest's entries, each with its row."""
    rows = {e.production_number: e for e in edition.entries.select_related("item", "version__blob", "acquisition")}
    out = []
    for m in edition.manifest["entries"]:
        entry = rows.get(m["production_number"])
        if entry is None:  # the trigger makes this impossible; refuse rather than guess
            raise ExportError(f"{m['production_number']} is in the frozen record but not in the edition.")
        out.append((m, entry))
    return out


def _read(blob: Blob, where: str) -> bytes:
    try:
        data = blob.path.read_bytes()
    except volumes.VolumeOffline as exc:
        raise ExportError(f"The drive holding the file of {where} is not connected. Connect it and try "
                          "again.") from exc
    except OSError as exc:
        raise ExportError(f"The stored file of {where} is missing, so it can't be exported.") from exc
    if _sha(data) != blob.sha256:
        raise ExportError(f"The stored file of {where} is damaged (it no longer matches its fingerprint), so it "
                          "can't be exported.")
    return data


def _source_blob(m: dict, entry: ProductionEntry) -> Blob:
    """The exact stored file the frozen record names: the version itself, or one of its PDF copies."""
    version = entry.version
    where = f"{entry.production_number}"
    sha = m.get("file_sha256")
    if not sha:
        raise ExportError(f"{where} has no PDF copy in the frozen record. Make a new edition once the PDF copy "
                          "is ready.")
    if version.blob.sha256 == sha:
        return version.blob
    rendition = (Rendition.objects.filter(source_version=version, kind__in=services.PDF_RENDITIONS,
                                          blob__sha256=sha).select_related("blob").first())
    if rendition is None:
        raise ExportError(f"The PDF copy of {where} recorded at freeze is no longer stored.")
    return rendition.blob


def _recheck(user, edition: ProductionEdition, rows) -> None:
    """Access policy again, now: something may have been marked privileged or restricted since the freeze."""
    proceeding = edition.production.proceeding
    blocked = []
    for _m, entry in rows:
        decision = policy.decide(user, proceeding, version=entry.version, acquisition=entry.acquisition,
                                 destination=policy.EXPORT_SHARED)
        if not decision.allowed:
            reason = policy.FLAG_LABELS.get(decision.reason_code, decision.reason_code)
            blocked.append({"production_number": entry.production_number, "label": entry.item.label,
                            "reason_code": decision.reason_code,
                            "message": f"{entry.production_number} ({entry.item.label}) can no longer be shared: "
                                       f"{str(reason).rstrip('.').lower()}. Make a new edition without it."})
    if blocked:
        raise PolicyBlocked(blocked)


def _ext(entry: ProductionEntry) -> str:
    suffix = PurePosixPath(entry.version.original_name or "").suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return NATIVE_EXT.get(entry.version.kind, ".bin")


# ------------------------------------------------------------------ PDF tables


class _TablePDF(FPDF):
    def __init__(self, *, banner: str, footer_line: str):
        super().__init__(orientation="L", unit="mm", format="Letter")
        self.banner, self.footer_line = banner, footer_line
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(12, 12, 12)
        self.alias_nb_pages()
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))

    def header(self):
        if self.banner:
            self.set_font("Body", "B", 9)
            self.cell(0, 6, self.banner, border=1, align="C", new_x="LMARGIN", new_y="NEXT")
            self.ln(2)

    def footer(self):
        self.set_y(-11)
        self.set_font("Body", "", 7.5)
        self.cell(0, 5, f"{self.footer_line}  |  Page {self.page_no()} of {{nb}}", align="C")


def _table_pdf(*, banner: str, title: str, lines: list[str], columns: list[str], rows: list[list[str]],
               widths: list[float], frozen_at) -> bytes:
    doc = _TablePDF(banner=banner, footer_line=title)
    doc.set_creation_date((frozen_at or datetime(2026, 1, 1, tzinfo=dt_timezone.utc)).astimezone(dt_timezone.utc))
    doc.add_page()
    doc.set_font("Body", "B", 12)
    doc.multi_cell(0, 6, title, new_x="LMARGIN", new_y="NEXT")
    doc.set_font("Body", "", 9)
    for line in lines:
        doc.multi_cell(0, 5, line, new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)
    doc.set_font("Body", "", 8)
    with doc.table(col_widths=widths, text_align="LEFT", line_height=4.5) as table:
        head = table.row()
        for c in columns:
            head.cell(c)
        for r in rows:
            row = table.row()
            for c in r:
                row.cell(c)
    return bytes(doc.output())


def _csv(columns: list[str], rows: list[list[str]], *, first_line: str = "") -> bytes:
    buf = io.StringIO()
    if first_line:
        buf.write(first_line + "\r\n")
    w = csv.writer(buf)
    w.writerow(columns)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


# ------------------------------------------------------------------ (a) production folder


def _heading(edition: ProductionEdition) -> tuple[str, list[str]]:
    production, proceeding = edition.production, edition.production.proceeding
    title = f"{production.title} — edition {edition.number}"
    lines = [x for x in (
        f"{proceeding.title}" + (f", court file {proceeding.court_file_number}" if proceeding.court_file_number else ""),
        f"Produced to: {production.recipient}" if production.recipient else "",
        f"Frozen on {edition.frozen_at.date().isoformat()}" if edition.frozen_at else "",
    ) if x]
    return title, lines


def build_folder(edition: ProductionEdition, user) -> ExportResult:
    """The production folder as a deterministic ZIP, checked by ``leaks.check``. Raises ExportError."""
    edition = _frozen(edition)
    proceeding = edition.production.proceeding
    rows = _entries(edition)
    _recheck(user, edition, rows)

    files: dict[str, bytes] = {}
    documents: dict[str, dict] = {}
    listed = []
    for m, entry in rows:
        number = entry.production_number
        source = _source_blob(m, entry) if m["format"] == Format.PDF else entry.version.blob
        data = _read(source, number)
        pages = m.get("page_count")
        is_pdf = (
            m["format"] == Format.PDF or entry.version.kind == DocumentVersion.Kind.PDF
            or source.media_type == "application/pdf" or _ext(entry) == ".pdf" or b"%PDF-" in data[:1024]
        )
        try:
            exact_version = source.sha256 == entry.version.blob.sha256
            ocr_rendition = not exact_version and Rendition.objects.filter(
                source_version=entry.version, blob=source, kind=Rendition.Kind.OCR_PDF
            ).exists()
            data = sharing.prepare_version(user, proceeding, entry.version, data, is_pdf=is_pdf,
                                           exact_version=exact_version, ocr_rendition=ocr_rendition,
                                           can_rebuild=m["format"] == Format.PDF)
        except UnsafePdf as exc:
            raise ExportError(f"{number} cannot be shared. {exc}") from exc
        if m["format"] == Format.PDF:
            try:
                data, pages = stamp_pdf(data, number)
            except StampError as exc:
                raise ExportError(f"The PDF copy of {number} could not be stamped. {exc}") from exc
            name = f"documents/{_slug(number)}.pdf"
        else:
            if source.sha256 != m["blob_sha256"]:
                raise ExportError(f"The stored file of {number} is not the one recorded at freeze.")
            name = f"documents/{_slug(number)}{_ext(entry)}"
        files[name] = data
        documents[name] = {"sha256": _sha(data), "source_sha256": source.sha256}
        date = entry.item.document_date.isoformat() if entry.item.document_date else ""
        listed.append({"production_number": number, "file": name, "format": m["format"],
                       "format_label": Format(m["format"]).label, "pages": pages, "document_date": date,
                       "sha256": documents[name]["sha256"]})

    title, lines = _heading(edition)
    table = [[d["production_number"], d["file"], d["format_label"], str(d["pages"] or ""), d["document_date"],
              d["sha256"]] for d in listed]
    withdrawn = [{"production_number": w["production_number"], "since_edition": w["since_edition"]}
                 for w in edition.manifest.get("withdrawn", [])]
    if withdrawn:
        lines.append("Withdrawn since the previous edition: " + ", ".join(w["production_number"] for w in withdrawn))
    files["index.csv"] = _csv(INDEX_COLUMNS, table)
    files["index.pdf"] = _table_pdf(banner="", title=title, lines=lines, columns=INDEX_COLUMNS, rows=table,
                                    widths=[24, 40, 22, 12, 24, 110], frozen_at=edition.frozen_at)
    production = edition.production
    files["production.json"] = _json_bytes({
        "format": FOLDER_FORMAT,
        "case": {"title": proceeding.title, "court_file_number": proceeding.court_file_number},
        "production": {"title": production.title, "recipient": production.recipient},
        "edition": edition.number,
        "frozen_on": edition.frozen_at.date().isoformat() if edition.frozen_at else None,
        "documents": [{k: d[k] for k in ("production_number", "file", "format", "pages", "document_date",
                                         "sha256")} for d in listed],
        "withdrawn": withdrawn,
    })
    content, manifest_sha = _zip(files, edition.frozen_at, FOLDER_FORMAT)

    findings = leaks.check(
        content, documents=documents,
        terms=leaks.collect_terms(proceeding, {e.item_id for _m, e in rows}),
        blocked=leaks.blocked_hashes(user, proceeding),
        allowed_text=" ".join([*INDEX_COLUMNS, title, *lines, production.title, production.recipient,
                               *(Format(f).label for f in Format.values)]),
    )
    if findings:
        raise LeakFound(findings)
    filename = f"production-{_slug(proceeding.code)}-{_slug(production.title)}-ed{edition.number}.zip"
    audit.record(user, AUDIT_FOLDER_EXPORTED, proceeding=proceeding,
                 target=("production edition", edition.id, f"{production.title} ed. {edition.number}"),
                 detail={"filename": filename, "documents": len(documents), "manifest_sha256": manifest_sha,
                         "edition_manifest_sha256": edition.manifest_sha256})
    return ExportResult(filename=filename, content=content, manifest_sha256=manifest_sha,
                        file_count=len(files) + 2, documents=documents)


# ------------------------------------------------------------------ (b) private log


def _reason(proceeding, entry: ProductionEntry) -> str:
    grant = (UseGrant.objects.filter(acquisition=entry.acquisition, proceeding=proceeding,
                                     status=UseGrant.Status.APPROVED, audience=UseGrant.Audience.SHAREABLE)
             .select_related("reviewed_by").order_by("-reviewed_at", "-id").first()) if entry.acquisition_id else None
    if grant is None:
        return "No approved shareable use is on record now."
    who = f" by {grant.reviewed_by.get_username()}" if grant.reviewed_by else ""
    when = f" on {grant.reviewed_at.date().isoformat()}" if grant.reviewed_at else ""
    because = f": {grant.basis.strip()}" if grant.basis.strip() else ""
    return f"Approved for sharing in this case{who}{when}{because}"


def build_private_log(edition: ProductionEdition, user) -> ExportResult:
    """The user's private log as a ZIP: private-log.pdf (stamped PRIVATE on every page), private-log.csv,
    edition-manifest.json, manifest.json and verify_pack.py."""
    edition = _frozen(edition)
    proceeding, production = edition.production.proceeding, edition.production
    rows = _entries(edition)
    table = []
    for m, entry in rows:
        b, w = preflight.check_entry(proceeding, entry, user=user)
        checks = " ".join(p["message"] for p in b + w) or "None."
        table.append([entry.production_number, entry.item.label, str(entry.version.number), entry.item.title,
                      Format(m["format"]).label, str(m.get("page_count") or ""), _reason(proceeding, entry), checks])
    for w in edition.manifest.get("withdrawn", []):
        table.append([w["production_number"], w["evidence_label"], str(w["version"]), "", "", "",
                      f"Withdrawn in this edition (produced in edition {w['since_edition']}).", ""])
    title, lines = _heading(edition)
    lines = [f"Case {proceeding.code}", *lines, f"Edition manifest SHA-256: {edition.manifest_sha256}"]
    files = {
        "private-log.csv": _csv(PRIVATE_COLUMNS, table, first_line=STAMP_PRIVATE),
        "private-log.pdf": _table_pdf(banner=STAMP_PRIVATE, title=f"Private production log — {title}", lines=lines,
                                      columns=PRIVATE_COLUMNS, rows=table, widths=[20, 20, 12, 40, 18, 11, 60, 74],
                                      frozen_at=edition.frozen_at),
        "edition-manifest.json": _json_bytes({"format": PRIVATE_FORMAT, "stamp": STAMP_PRIVATE,
                                              "manifest_sha256": edition.manifest_sha256,
                                              "manifest": edition.manifest}),
    }
    content, manifest_sha = _zip(files, edition.frozen_at, PRIVATE_FORMAT)
    filename = f"PRIVATE-production-log-{_slug(proceeding.code)}-{_slug(production.title)}-ed{edition.number}.zip"
    audit.record(user, AUDIT_PRIVATE_LOG_EXPORTED, proceeding=proceeding,
                 target=("production edition", edition.id, f"{production.title} ed. {edition.number}"),
                 detail={"filename": filename, "manifest_sha256": manifest_sha})
    return ExportResult(filename=filename, content=content, manifest_sha256=manifest_sha, file_count=len(files) + 2)
