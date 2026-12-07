"""Fixed PDF reading copy for an email.

Renders the parsed email (headers, declared attachment list, body, quoted text,
and signature) to a deterministic, offline PDF using fpdf2, commits it to the
vault as a Rendition(kind=FIXED_PDF), and extracts page geometry so the email
can be read in PdfReader, cited with page anchors, and placed in binders.

No remote resources or scripts are ever touched; only the already-parsed text
from the vault bytes is rendered.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path

from fpdf import FPDF

from caseorg_core.documents import vault
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction import pdf as pdf_extract
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

log = logging.getLogger(__name__)

PDF_PIPELINE = "email-pdf-v1"
DEJAVU_REG = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
DEJAVU_MONO = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")


def _safe_text(text: str, *, unicode_font: bool) -> str:
    """Replace control chars / unsupported glyphs so fpdf2 never fails on odd mail bytes."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    # Strip ASCII control characters other than \n and \t
    cleaned = "".join(ch if (ch in "\n\t" or ord(ch) >= 32) else " " for ch in cleaned)
    cleaned = cleaned.replace("\t", "    ")
    if not unicode_font:
        return cleaned.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned


class _EmailPDF(FPDF):
    def __init__(self, label: str):
        super().__init__(orientation="P", unit="mm", format="Letter")
        self.label = label
        self.set_auto_page_break(auto=True, margin=16)
        self.set_margins(15, 15, 15)
        self.alias_nb_pages()
        self.unicode_font = False
        if DEJAVU_REG.exists() and DEJAVU_BOLD.exists():
            self.add_font("Body", "", str(DEJAVU_REG))
            self.add_font("Body", "B", str(DEJAVU_BOLD))
            self.unicode_font = True
        self.font_name = "Body" if self.unicode_font else "Helvetica"

    def footer(self):
        self.set_y(-12)
        self.set_font(self.font_name, "", 8)
        self.set_text_color(110, 110, 110)
        text = _safe_text(
            f"{self.label}  |  Fixed PDF reading copy  |  Page {self.page_no()} of {{nb}}",
            unicode_font=self.unicode_font,
        )
        self.cell(0, 6, text, align="C")


def _fmt_size(size: int | None) -> str:
    if size is None:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def render_email_pdf(
    dest: Path,
    *,
    label: str,
    subject: str,
    participants: list[tuple[str, str, str]],
    date_reported: str,
    date_raw: str,
    message_id: str,
    custodian: str,
    attachments: list[tuple[str, int | None]],
    sections: list[tuple[str, str]],
) -> None:
    """Render one parsed email to `dest` (a PDF path)."""
    doc = _EmailPDF(label)
    doc.add_page()
    u = doc.unicode_font
    fn = doc.font_name

    # Top title
    doc.set_text_color(25, 25, 25)
    doc.set_font(fn, "B", 12)
    title = _safe_text(subject or "(no subject)", unicode_font=u)
    doc.multi_cell(0, 6, title)
    doc.set_font(fn, "", 8.5)
    doc.set_text_color(95, 95, 95)
    doc.cell(0, 5, _safe_text(f"Evidence {label}  |  Fixed PDF reading copy of email", unicode_font=u), new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)

    # Header block
    by_role: dict[str, list[str]] = {}
    for role, name, addr in participants:
        disp = f"{name} <{addr}>" if name and addr else (name or addr)
        if disp:
            by_role.setdefault(role, []).append(disp)

    meta_rows: list[tuple[str, str]] = []
    for role, caption in [("from", "From"), ("sender", "Sender"), ("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"), ("reply_to", "Reply-To")]:
        if by_role.get(role):
            meta_rows.append((caption, ", ".join(by_role[role])))
    date_str = date_reported or date_raw or "(not stated)"
    if date_raw and date_reported and date_raw != date_reported:
        date_str = f"{date_reported}  (header: {date_raw})"
    meta_rows.append(("Date", date_str))
    if message_id:
        meta_rows.append(("Message-ID", message_id))
    if custodian:
        meta_rows.append(("Custodian", custodian))
    if attachments:
        att_text = ", ".join(f"{name} ({_fmt_size(sz)})" if sz is not None else name for name, sz in attachments)
        meta_rows.append(("Attachments", att_text))

    doc.set_text_color(30, 30, 30)
    for caption, value in meta_rows:
        doc.set_font(fn, "B", 9)
        doc.cell(26, 5, _safe_text(f"{caption}:", unicode_font=u))
        doc.set_font(fn, "", 9)
        doc.multi_cell(0, 5, _safe_text(value, unicode_font=u), new_x="LMARGIN", new_y="NEXT")

    doc.ln(2)
    doc.set_draw_color(190, 190, 190)
    y = doc.get_y()
    doc.line(doc.l_margin, y, doc.w - doc.r_margin, y)
    doc.ln(4)

    # Body sections (skip "header" section since structured headers are rendered above)
    body_sections = [(seg, txt) for seg, txt in sections if seg != "header" and (txt or "").strip()]
    if not body_sections:
        doc.set_font(fn, "", 9.5)
        doc.set_text_color(110, 110, 110)
        doc.multi_cell(0, 5, "(No readable text body.)")
    else:
        for seg, txt in body_sections:
            safe = _safe_text(txt, unicode_font=u)
            if seg == "quote":
                doc.set_text_color(90, 90, 90)
                doc.set_font(fn, "", 9)
                doc.set_x(doc.l_margin + 5)
                doc.multi_cell(doc.w - doc.l_margin - doc.r_margin - 5, 4.8, safe, new_x="LMARGIN", new_y="NEXT")
            elif seg == "signature":
                doc.ln(1)
                doc.set_text_color(100, 100, 100)
                doc.set_font(fn, "", 8.5)
                doc.multi_cell(0, 4.5, safe, new_x="LMARGIN", new_y="NEXT")
            else:
                doc.set_text_color(20, 20, 20)
                doc.set_font(fn, "", 9.5)
                doc.multi_cell(0, 5, safe, new_x="LMARGIN", new_y="NEXT")
            doc.ln(2)

    doc.output(str(dest))


def _page_hint_for(section_text: str, page_norms: list[tuple[int, str]]) -> int:
    if not page_norms:
        return 1
    norm = normalize_for_search(section_text)
    if not norm:
        return 1
    needle = norm[:80].strip()
    for pno, pnorm in page_norms:
        if needle and needle in pnorm:
            return pno
    # Fall back to first 30 chars
    short = norm[:30].strip()
    for pno, pnorm in page_norms:
        if short and short in pnorm:
            return pno
    return 1


def build_email_pdf(run: ExtractionRun, version: DocumentVersion, parsed, *, custodian: str = "") -> tuple[Rendition, list[pdf_extract.PageText]]:
    """Render, store and extract page blocks for an email's fixed PDF reading copy."""
    import fpdf as fpdf_mod

    work = Path(tempfile.mkdtemp(prefix=f"email-pdf-{run.id}-", dir=vault.tmp_dir()))
    try:
        out_pdf = work / f"{version.evidence_item.label}.pdf"
        participants = [(role, name, addr) for role, _, name, addr in parsed.participants]
        attachments = [
            (p.filename_raw or p.content_type, p.size)
            for p in parsed.parts
            if p.role in {"attachment", "embedded_message"}
        ]
        sections = [(s.segment, s.text) for s in parsed.sections]
        render_email_pdf(
            out_pdf,
            label=version.evidence_item.label,
            subject=parsed.subject,
            participants=participants,
            date_reported=parsed.date_reported,
            date_raw=parsed.date_raw,
            message_id=parsed.message_id_raw or parsed.message_id,
            custodian=custodian,
            attachments=attachments,
            sections=sections,
        )
        pages = pdf_extract.pages_of(out_pdf, SourceBlock.Origin.EMBEDDED)
        temp = vault.receive_path(out_pdf)
        blob, _ = vault.commit(temp, "application/pdf")
        fpdf_ver = getattr(fpdf_mod, "__version__", "unknown")
        rendition = Rendition.objects.create(
            source_version=version,
            blob=blob,
            kind=Rendition.Kind.FIXED_PDF,
            pipeline_version=PDF_PIPELINE,
            options={"pages": len(pages)},
            tool_versions={"fpdf2": fpdf_ver},
            produced_by=run,
        )
        run.rendition = rendition
        run.page_count = len(pages)
        run.details = {**(run.details or {}), "rendering": {"converter": f"fpdf2 {fpdf_ver}", "pages": len(pages)}}
        run.save(update_fields=["rendition", "page_count", "details"])
        return rendition, pages
    finally:
        shutil.rmtree(work, ignore_errors=True)
