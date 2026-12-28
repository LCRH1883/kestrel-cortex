"""Render a self-contained brief with internal PDF links to its cited evidence."""

from io import BytesIO

from fpdf import FPDF
from rest_framework.exceptions import ValidationError

from caseorg_core.platform.fonts import font_path

from .report_figures import draw_figures


class BriefPDF(FPDF):
    def footer(self):
        self.set_y(-14)
        self.set_font("Body", size=9)
        self.set_text_color(75, 85, 99)
        self.cell(0, 5, f"Kestrel Cortex OSINT   /   {self.page_no()}", align="R")

    def paragraph(self, value, *, size=11, bold=False, color=(30, 40, 52), link=None):
        self.set_text_color(*color)
        self.set_font("Body", style="B" if bold else "", size=size)
        self.multi_cell(0, size * 0.49, value, align="L", new_x="LMARGIN", new_y="NEXT", link=link)

    def heading(self, title):
        if self.will_page_break(29):
            self.add_page()
        self.ln(3)
        self.paragraph(title, size=15, bold=True)
        self.ln(1.5)


def render_pdf(manifest, region_images=None):
    pdf = BriefPDF(unit="mm", format="A4")
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(auto=True, margin=22)
    for style, suffix, cjk in (("", "", "Regular"), ("B", "-Bold", "Bold")):
        pdf.add_font("Body", style, str(font_path(f"DejaVuSans{suffix}")))
        pdf.add_font("CJK", style, str(font_path(f"NotoSansCJKkr-{cjk}")))
    pdf.set_fallback_fonts(["CJK"])
    pdf.set_title(manifest["title"])
    pdf.add_page()
    pdf.paragraph("Investigation report", size=11, color=(41, 79, 108))
    pdf.paragraph(manifest["title"], size=24, bold=True)
    pdf.ln(4)
    if manifest.get("summary"):
        pdf.heading("Executive summary")
        pdf.paragraph(manifest["summary"])
    links = {source["number"]: pdf.add_link() for source in manifest["sources"]}
    for finding in manifest["findings"]:
        pdf.heading(finding["title"])
        pdf.paragraph(finding["body"])
        pdf.ln(2)
        pdf.paragraph(f"Confidence: {finding['confidence']}", size=10, bold=True)
        if finding["review_date"]:
            pdf.paragraph(f"Review date: {finding['review_date']}", size=10)
        if finding["rationale"]:
            pdf.paragraph(finding["rationale"], size=10)
        for citation in finding["citations"]:
            n = citation["number"]
            label = citation["role"].capitalize()
            if citation.get("capture_side"):
                label = f"{citation['capture_side'].capitalize()} capture"
                if citation["role"] != "supports":
                    label += f" · {citation['role']}"
            pdf.paragraph(f"{label}   [{n}]", size=10,
                          color=(26, 74, 111), link=links[n])
        pdf.ln(3)
    draw_figures(pdf, manifest.get("figures", []), links)
    pdf.add_page()
    pdf.paragraph("Source appendix", size=22, bold=True)
    if manifest["repeats"]:
        pdf.heading("Repeated evidence")
        pdf.paragraph("These citations may rely on the same underlying evidence.", size=10)
        for group in manifest["repeats"]:
            pdf.set_text_color(30, 40, 52)
            pdf.write(5, group["label"] + "   ")
            pdf.set_text_color(26, 74, 111)
            for number in group["source_numbers"]:
                pdf.write(5, f"[{number}] ", link=links[number])
            pdf.ln(6)
    for source in manifest["sources"]:
        box = source.get("region")
        if pdf.will_page_break(165 if box else 55):
            pdf.add_page()
        n = source["number"]
        pdf.set_link(links[n], y=pdf.get_y())
        pdf.heading(f"[{n}]  {source['filename']}")
        pdf.paragraph(f"Original {source['original_id']}  /  Version {source['version']}  /  {source['locator']}",
                      size=10, bold=True)
        pdf.paragraph(f"Source reliability: {source['reliability']}", size=10)
        if source["publisher"]:
            pdf.paragraph(source["publisher"], size=10)
        if source["published_at"]:
            pdf.paragraph(f"Published {source['published_at']}", size=10)
        pdf.paragraph(f"Captured {source['captured_at']}", size=10)
        if source["source_url"]:
            pdf.paragraph(source["source_url"], size=10)
        pdf.paragraph(f"SHA-256  {source['sha256']}", size=9)
        if source["excerpt"]:
            pdf.ln(2)
            pdf.paragraph(source["excerpt"])
        if box:
            # Use the verified, immutable crop only. The rest of the page is never embedded.
            png = (region_images or {}).get(source["anchor_id"])
            if not png:
                raise ValidationError("A selected image region could not be verified.")
            ratio = min(165 / box["width"], 100 / box["height"], 0.35)
            if pdf.will_page_break(box["height"] * ratio + 12):
                pdf.add_page()
                pdf.heading(f"[{n}]  Selected region")
            pdf.ln(2)
            pdf.image(BytesIO(png), w=box["width"] * ratio, h=box["height"] * ratio)
            pdf.paragraph(f"Region SHA-256  {box['sha256']}", size=9)
        pdf.ln(4)
    if any(font.missing_glyphs for font in pdf.fonts.values()):
        raise ValidationError("The selected text contains characters the bundled PDF fonts cannot render.")
    return bytes(pdf.output())
