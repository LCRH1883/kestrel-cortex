"""Render a frozen report (``reports.collect`` data) into its files, and the first-page HTML preview.

Files: ``<kind>.docx`` (``report_docx``), ``<kind>.xlsx`` and ``<kind>.pdf`` (``report_tables``); with the
"zip of cited documents" option, also ``<kind>-pack.zip`` holding the report files, every cited document under
``documents/`` (the paths the Word links point at) and a ``manifest.json`` with hashes. Everything written comes
from ``data`` plus fixed words; the cited documents are read only after the export gate cleared them.
Every page carries the header line and the audience stamp (private: "PRIVATE — DO NOT DISTRIBUTE").
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import zipfile

from caseorg_legal.binders.export import STAMP_PRIVATE, STAMP_SHAREABLE

MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "zip": "application/zip",
}
QUOTE_CHARS = 240
PREVIEW_ROWS = 12
# The preview sits in a narrow column, so a table shows its first columns only; the report keeps them all.
PREVIEW_COLUMNS = 3
ZIP_TIME = (2000, 1, 1, 0, 0, 0)
COLUMN_LABELS = {
    "date": "Date", "event": "Event", "kind": "Kind", "issues": "Issues", "people": "People",
    "sources": "Sources", "dispute": "Dispute", "tags": "Tags", "notes": "Notes",
}


# ------------------------------------------------------------------ shared text


def stamp(data: dict) -> str:
    return STAMP_SHAREABLE if data.get("audience") == "shareable" else STAMP_PRIVATE


def page_header(data: dict) -> str:
    """The line on top of every page: the user's header line, then the audience stamp."""
    line = data.get("header_line") or ""
    return f"{line} · {stamp(data)}" if line else stamp(data)


def sources_by_ref(data: dict) -> dict[str, dict]:
    return {s["ref"]: s for s in data.get("sources") or []}


def pages_text(src: dict) -> str:
    a, b = src.get("page_start"), src.get("page_end")
    if a is None:
        return ""
    if src.get("locator_label"):  # a transcript's page and line
        return src["locator_label"]
    return f"p. {a}" if b in (None, a) else f"pp. {a}–{b}"


def cite_label(src: dict) -> str:
    label = src["case_labels"][0] if src.get("case_labels") else src["evidence_label"]
    pages = pages_text(src)
    return f"{label} {pages}" if pages else label


def quote_text(src: dict) -> str:
    q = " ".join((src.get("quote") or "").split())
    if not q:
        return ""
    return q if len(q) <= QUOTE_CHARS else q[: QUOTE_CHARS - 1].rstrip() + "…"


def cites(data: dict, refs: list[str]) -> list[tuple[str, str, str]]:
    """``[(label, quote or "", link or "")]`` for a row's sources, following the options."""
    opts = data.get("options") or {}
    by_ref = sources_by_ref(data)
    out = []
    for ref in refs:
        s = by_ref.get(ref)
        if s is None:
            continue
        quote = quote_text(s) if opts.get("quote_sources") else ""
        link = s.get("file", "") if opts.get("link_cites") else ""
        out.append((cite_label(s), quote, link))
    return out


def cites_plain(data: dict, refs: list[str]) -> str:
    parts = []
    for label, quote, _link in cites(data, refs):
        parts.append(f"{label} (“{quote}”)" if quote else label)
    return "; ".join(parts)


def cell(data: dict, row: dict, column: str) -> str:
    """Plain text of one table column for a row."""
    if column == "date":
        return row["date_label"]
    if column == "event":
        return row["description"]
    if column == "kind":
        return row.get("kind", "")
    if column == "issues":
        return ", ".join(row.get("issues") or [])
    if column == "people":
        return ", ".join(f"{p['name']} ({p['role']})" for p in row.get("people") or [])
    if column == "sources":
        return cites_plain(data, row.get("sources") or [])
    if column == "dispute":
        return row.get("dispute", "")
    if column == "tags":
        return ", ".join(row.get("tags") or [])
    if column == "notes":
        return " / ".join(row.get("notes") or [])
    return ""


def rows_by_n(data: dict) -> dict[int, dict]:
    return {r["n"]: r for r in data.get("rows") or []}


# ------------------------------------------------------------------ preview


def _h(text) -> str:
    return html.escape(str(text or ""))


def _row_html(data: dict, row: dict, n: int) -> str:
    cite_bits = []
    for label, quote, _link in cites(data, row.get("sources") or []):
        cite_bits.append(f"<u>{_h(label)}</u>" + (f" (“{_h(quote)}”)" if quote else ""))
    dispute = f" <i>{_h(row['dispute'])}.</i>" if row.get("dispute") else ""
    notes = "".join(f" <i>Note: {_h(x)}</i>" for x in row.get("notes") or [])
    return (f"<p class=\"rp-row\">{n}. <b>{_h(row['date_label'])}.</b> {_h(row['description'])} "
            f"{'; '.join(cite_bits)}{dispute}{notes}</p>")


def preview_html(data: dict) -> str:
    """Roughly the first page of the report as safe HTML (escaped text, fixed tags only)."""
    out = [f"<div class=\"rp-head\">{_h(page_header(data))}</div>", f"<h3>{_h(data.get('title'))}</h3>"]
    kind = data.get("kind")
    by_n = rows_by_n(data)
    budget = PREVIEW_ROWS
    if kind == "events_by_issue":
        for issue in data.get("issues") or []:
            if budget <= 0:
                break
            out.append(f"<p class=\"rp-issue\"><b>{_h(issue['local_id'])} {_h(issue['title'])}</b></p>")
            if not issue["rows"]:
                out.append("<p class=\"rp-none\">No events.</p>")
            for n in issue["rows"][:budget]:
                out.append(_row_html(data, by_n[n], n))
            budget -= max(1, len(issue["rows"]))
    elif kind == "people_with_events":
        for person in data.get("people") or []:
            if budget <= 0:
                break
            out.append(f"<p class=\"rp-issue\"><b>{_h(person['name'])}</b> ({_h(', '.join(person['roles']))})</p>")
            for n in person["rows"][:budget]:
                out.append(_row_html(data, by_n[n], n))
            budget -= max(1, len(person["rows"]))
    elif kind in ("document_list", "exhibit_list"):
        items = data.get("exhibits") if kind == "exhibit_list" else data.get("documents")
        head = ("Exhibit", "Document", "Title") if kind == "exhibit_list" else ("Document", "Title", "Pages cited")
        out.append("<table class=\"rp-table\"><thead><tr>" + "".join(f"<th>{h}</th>" for h in head)
                   + "</tr></thead><tbody>")
        for d in (items or [])[:PREVIEW_ROWS]:
            vals = ((d["designation"], d["evidence_label"], d["title"]) if kind == "exhibit_list"
                    else (d["evidence_label"], d["title"], ", ".join(d["pages"])))
            out.append("<tr>" + "".join(f"<td>{_h(v)}</td>" for v in vals) + "</tr>")
        out.append("</tbody></table>")
    elif kind == "places_and_things":
        for thing in data.get("things") or []:
            if budget <= 0:
                break
            out.append(f"<p class=\"rp-issue\"><b>{_h(thing['name'])}</b> ({_h(thing['kind_label'])})</p>")
            for e in thing["events"][:budget]:
                out.append(_row_html(data, by_n[e["n"]], e["n"]))
            budget -= max(1, len(thing["events"]))
    elif kind == "transcript_excerpts":
        out.append("<table class=\"rp-table\"><thead><tr><th>Witness</th><th>Page:line</th><th>Side</th>"
                   "<th>Issues</th></tr></thead><tbody>")
        flat = [(g["witness"], x) for g in data.get("witnesses") or [] for x in g["excerpts"]]
        for witness, x in flat[:PREVIEW_ROWS]:
            vals = (witness, x["cite"], x["side"], ", ".join(x["issues"]))
            out.append("<tr>" + "".join(f"<td>{_h(v)}</td>" for v in vals) + "</tr>")
        out.append("</tbody></table>")
        if not flat:
            out.append("<p class=\"rp-none\">No excerpts match.</p>")
        return "\n".join(out)
    elif kind in ("chronology_table", "events_spreadsheet"):
        chosen = (data.get("options") or {}).get("columns") or ["date", "event", "sources"]
        cols = chosen[:PREVIEW_COLUMNS]
        if len(chosen) > len(cols):
            out.append(f"<p class=\"rp-cols\">The preview shows the first {len(cols)} of {len(chosen)} columns; "
                       "the report has them all.</p>")
        out.append("<table class=\"rp-table\"><thead><tr>"
                   + "".join(f"<th>{COLUMN_LABELS[c]}</th>" for c in cols) + "</tr></thead><tbody>")
        for r in (data.get("rows") or [])[:PREVIEW_ROWS]:
            out.append("<tr>" + "".join(f"<td>{_h(cell(data, r, c))}</td>" for c in cols) + "</tr>")
        out.append("</tbody></table>")
    else:
        for r in (data.get("rows") or [])[:PREVIEW_ROWS]:
            out.append(_row_html(data, r, r["n"]))
    if not data.get("rows"):
        out.append("<p class=\"rp-none\">No events match.</p>")
    return "\n".join(out)


# ------------------------------------------------------------------ render


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _pack(data: dict, files: list[tuple[str, str, bytes]], documents: dict[str, object]) -> bytes:
    entries: dict[str, bytes] = {name: content for name, _mt, content in files}
    missing = []
    for path, version in sorted(documents.items()):
        try:
            entries[path] = version.blob.path.read_bytes()
        except (OSError, AttributeError, ValueError):
            missing.append(path)
    manifest = {
        "format": "case-organizer.report-pack/1",
        "title": data.get("title"),
        "audience": data.get("audience"),
        "files": [{"name": n, "sha256": _sha(b), "size": len(b)} for n, b in sorted(entries.items())],
        "not_available": missing,
    }
    entries["manifest.json"] = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, entries[name])
    return buf.getvalue()


def render(data: dict, formats: list[str], documents: dict[str, object] | None = None) -> list[tuple[str, str, bytes]]:
    from . import report_docx, report_tables

    kind = data["kind"]
    files: list[tuple[str, str, bytes]] = []
    for fmt in formats:
        if fmt == "docx":
            files.append((f"{kind}.docx", MEDIA["docx"], report_docx.render(data)))
        elif fmt == "xlsx":
            files.append((f"{kind}.xlsx", MEDIA["xlsx"], report_tables.render_xlsx(data)))
        elif fmt == "pdf":
            files.append((f"{kind}.pdf", MEDIA["pdf"], report_tables.render_pdf(data)))
    if (data.get("options") or {}).get("zip_documents"):
        files.append((f"{kind}-pack.zip", MEDIA["zip"], _pack(data, files, documents or {})))
    return files
