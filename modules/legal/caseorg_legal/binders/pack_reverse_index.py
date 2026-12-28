"""The printable reverse index of a hearing pack (PDF and HTML) and its confidentiality stamps."""

from __future__ import annotations

import html

from fpdf import FPDF

from caseorg_core.platform.fonts import font_path

from .models import Audience

STAMP_PRIVATE = "PRIVATE — DO NOT DISTRIBUTE"
STAMP_SHAREABLE = "SHAREABLE COURT EDITION"


def _safe_pdf_text(text: str, *, unicode_font: bool) -> str:
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    cleaned = "".join(ch if (ch in "\n\t" or ord(ch) >= 32) else " " for ch in cleaned)
    cleaned = cleaned.replace("\t", "    ")
    if not unicode_font:
        return cleaned.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned


class _ReverseIndexPDF(FPDF):
    def __init__(self, *, stamp: str, header_line: str, sha_prefix: str):
        super().__init__(orientation="L", unit="mm", format="Letter")
        self.stamp = stamp
        self.header_line = header_line
        self.sha_prefix = sha_prefix
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(12, 14, 12)
        self.alias_nb_pages()
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))
        self.unicode_font = True
        self.font_name = "Body"

    def footer(self):
        self.set_y(-11)
        self.set_font(self.font_name, "", 7.5)
        self.set_text_color(100, 100, 100)
        text = _safe_pdf_text(
            f"{self.stamp}  |  {self.header_line}  |  Manifest {self.sha_prefix}  |  Page {self.page_no()} of {{nb}}",
            unicode_font=self.unicode_font,
        )
        self.cell(0, 5, text, align="C")


def _render_reverse_index_pdf(index_data: dict, *, audience: str) -> bytes:
    """Render the printable reverse index offline via fpdf2 + DejaVuSans."""
    stamp = STAMP_PRIVATE if audience == Audience.PRIVATE else STAMP_SHAREABLE
    proc = index_data["proceeding"]
    binder = index_data["binder"]
    ed = index_data["edition"]
    sha_prefix = (ed["manifest_sha256"] or "")[:16]
    header_line = f"{proc['code']} · {binder['title']} · Edition {ed['number']}"

    doc = _ReverseIndexPDF(stamp=stamp, header_line=header_line, sha_prefix=sha_prefix)
    doc.add_page()
    u = doc.unicode_font
    fn = doc.font_name

    # Stamp banner
    if audience == Audience.PRIVATE:
        doc.set_fill_color(248, 224, 224)
        doc.set_text_color(150, 24, 24)
    else:
        doc.set_fill_color(224, 240, 232)
        doc.set_text_color(18, 96, 56)
    doc.set_font(fn, "B", 9.5)
    doc.cell(0, 7, _safe_pdf_text(stamp, unicode_font=u), fill=True, new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)

    # Title & metadata
    doc.set_text_color(20, 20, 20)
    doc.set_font(fn, "B", 13)
    doc.cell(
        0,
        7,
        _safe_pdf_text(f"Reverse Binder Index — {binder['title']} (Edition {ed['number']})", unicode_font=u),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    doc.set_font(fn, "", 8.5)
    doc.set_text_color(75, 75, 75)
    meta_parts = [f"{proc['code']}: {proc['title']}"]
    if proc.get("court_file_number"):
        meta_parts.append(f"Court File {proc['court_file_number']}")
    if binder.get("hearing"):
        meta_parts.append(f"Hearing: {binder['hearing']}")
    meta_parts.append(f"Edition Manifest: {sha_prefix}")
    doc.cell(0, 5, _safe_pdf_text("  |  ".join(meta_parts), unicode_font=u), new_x="LMARGIN", new_y="NEXT")
    doc.ln(3)

    # Table columns (landscape Letter usable width = 279.4 - 24 = 255.4 mm)
    is_private = audience == Audience.PRIVATE
    if is_private:
        cols = [
            ("Vol", 12),
            ("Tab", 16),
            ("Leaf", 14),
            ("Printed", 18),
            ("Source", 30),
            ("PDF p.", 14),
            ("Title / Aliases", 78),
            ("Notes / Claims", 72),
        ]
    else:
        cols = [
            ("Vol", 12),
            ("Tab", 18),
            ("Leaf", 16),
            ("Printed", 20),
            ("Source", 34),
            ("PDF p.", 16),
            ("Title / Aliases", 138),
        ]

    def draw_header():
        doc.set_fill_color(236, 238, 242)
        doc.set_text_color(20, 20, 20)
        doc.set_font(fn, "B", 8)
        for label_txt, w in cols:
            doc.cell(w, 6, _safe_pdf_text(label_txt, unicode_font=u), border=1, fill=True)
        doc.ln()
        doc.set_font(fn, "", 7.5)

    draw_header()

    for row in index_data["leaves"]:
        if doc.get_y() > 192:
            doc.add_page()
            draw_header()
        src = f"{row['label']} v{row['version']}" if row.get("label") else row["kind"].upper()
        pdf_p = str(row["source_page"]) if row.get("source_page") is not None else "—"
        title_text = row.get("title") or row["kind"].capitalize()
        aliases = row.get("aliases") or []
        if aliases:
            title_text = f"{title_text} [{', '.join(aliases)}]"
        title_text = title_text[:95]

        vals = [
            str(row["volume"]),
            row.get("tab") or "—",
            str(row["leaf"]),
            row.get("printed_label") or "—",
            src,
            pdf_p,
            title_text,
        ]
        if is_private:
            extra_parts = []
            if row.get("note"):
                extra_parts.append(row["note"])
            claims = row.get("claims") or []
            if claims:
                extra_parts.append(
                    "Claims: "
                    + "; ".join(
                        f"{c.get('id', '')} {c.get('title', '')}".strip() for c in claims
                    )
                )
            vals.append(" | ".join(extra_parts)[:85])

        doc.set_text_color(30, 30, 30)
        for val, (_, w) in zip(vals, cols):
            doc.cell(w, 5.5, _safe_pdf_text(val, unicode_font=u), border="B")
        doc.ln()

    return bytes(doc.output())


def _render_reverse_index_html(index_data: dict, *, audience: str) -> bytes:
    """Render self-contained printable HTML reverse index with zero external URLs."""
    is_private = audience == Audience.PRIVATE
    stamp = STAMP_PRIVATE if is_private else STAMP_SHAREABLE
    stamp_class = "stamp-private" if is_private else "stamp-shareable"
    proc = index_data["proceeding"]
    binder = index_data["binder"]
    ed = index_data["edition"]
    sha_full = ed["manifest_sha256"] or ""
    sha_prefix = sha_full[:16]

    esc = html.escape
    rows_html = []
    prev_key = None
    for row in index_data["leaves"]:
        tab_key = (row["volume"], row["tab"])
        tr_classes = []
        if row["kind"] != "source":
            tr_classes.append("sheet")
        if prev_key is not None and tab_key != prev_key:
            tr_classes.append("tab-start")
        prev_key = tab_key

        src_cell = (
            f"{esc(row['label'])} v{row['version']}"
            if row.get("label")
            else esc(row["kind"].capitalize())
        )
        aliases_str = ", ".join(row.get("aliases") or [])
        title_cell = esc(row.get("title") or row["kind"].capitalize())
        if aliases_str:
            title_cell += f' <span class="alias">({esc(aliases_str)})</span>'
        pdf_page = str(row["source_page"]) if row.get("source_page") is not None else "—"

        extra_td = ""
        if is_private:
            parts = []
            if row.get("note"):
                parts.append(f'<div class="note">{esc(row["note"])}</div>')
            claims = row.get("claims") or []
            if claims:
                claim_str = ", ".join(
                    f"{c.get('id', '')} {c.get('title', '')}".strip() for c in claims
                )
                parts.append(f'<div class="claims">{esc(claim_str)}</div>')
            extra_td = f"<td>{''.join(parts)}</td>"

        cls_attr = f' class="{" ".join(tr_classes)}"' if tr_classes else ""
        rows_html.append(
            f"<tr{cls_attr}>"
            f"<td class=\"num\">{row['volume']}</td>"
            f"<td class=\"num\">{esc(row['tab'] or '—')}</td>"
            f"<td class=\"num\">{row['leaf']}</td>"
            f"<td class=\"num\">{esc(row['printed_label'] or '—')}</td>"
            f"<td class=\"mono\">{src_cell}</td>"
            f"<td class=\"num\">{esc(pdf_page)}</td>"
            f"<td>{title_cell}</td>"
            f"{extra_td}"
            f"</tr>"
        )

    extra_th = "<th>Notes / Linked Claims</th>" if is_private else ""
    hearing_part = f" · Hearing: {esc(binder['hearing'])}" if binder.get("hearing") else ""
    court_part = f" · Court File {esc(proc['court_file_number'])}" if proc.get("court_file_number") else ""

    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Reverse Index — {esc(binder['title'])} Edition {ed['number']}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: Georgia, "Times New Roman", serif; color: #111; background: #fff; margin: 24px 32px; }}
  .stamp {{ display: inline-block; padding: 4px 10px; font-family: system-ui, sans-serif; font-size: 12px; font-weight: 700; letter-spacing: 0.08em; border-radius: 3px; margin-bottom: 8px; }}
  .stamp-private {{ background: #fde8e8; color: #9b1c1c; border: 1px solid #f8b4b4; }}
  .stamp-shareable {{ background: #def7ec; color: #03543f; border: 1px solid #84e1bc; }}
  h1 {{ font-size: 22px; margin: 4px 0 6px; }}
  .meta {{ font-size: 13px; color: #444; margin: 2px 0; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }}
  .num {{ font-variant-numeric: tabular-nums; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 16px; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #d1d5db; padding: 5px 7px; text-align: left; vertical-align: top; }}
  th {{ border-bottom: 2px solid #111; font-size: 12px; background: #f9fafb; }}
  tr.sheet td {{ color: #6b7280; font-style: italic; }}
  tr.tab-start td {{ border-top: 2px solid #9ca3af; }}
  .alias {{ color: #4b5563; font-size: 12px; }}
  .note {{ color: #374151; }}
  .claims {{ color: #1e40af; font-size: 12px; margin-top: 2px; }}
  @media print {{
    body {{ margin: 0; }}
    tr {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
  <div class="stamp {stamp_class}">{esc(stamp)}</div>
  <h1>{esc(binder['title'])} — Edition {ed['number']}</h1>
  <p class="meta">{esc(proc['code'])} · {esc(proc['title'])}{court_part}{hearing_part}</p>
  <p class="meta">Edition Manifest SHA-256: <span class="mono" title="{esc(sha_full)}">{esc(sha_prefix)}</span> (full: <span class="mono">{esc(sha_full)}</span>)</p>
  <table>
    <thead>
      <tr>
        <th>Vol</th>
        <th>Tab</th>
        <th>Leaf</th>
        <th>Printed</th>
        <th>Source</th>
        <th>PDF p.</th>
        <th>Document</th>
        {extra_th}
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
</body>
</html>
"""
    return doc_html.encode("utf-8")
