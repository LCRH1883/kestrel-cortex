"""The fonts every PDF of chat text is drawn with (fpdf2): DejaVu Sans, with Noto Sans CJK KR behind it so Korean,
Chinese and Japanese print. Shared by the comparison's discrepancy report (``compare_pdf``) and, through this module,
by product modules that print chat messages. Both fonts ship with the app (``caseorg_core.platform.fonts``); a
missing font file is an error, never a quiet fallback. A character neither font has (emoji, rare Han characters
outside the bundled subset) prints as an empty box.
"""

from __future__ import annotations

from fpdf import FPDF

from caseorg_core.platform.fonts import font_path



class ChatPdf(FPDF):
    """An FPDF with the body font set up: ``self.body`` is the family to use, ``self.unicode`` says whether the
    real fonts are in use and ``self.cjk`` whether Korean, Chinese and Japanese can be printed (both always true:
    the fonts are bundled; the attributes stay for callers that word their notes on them)."""

    def __init__(self, orientation: str = "L", margin: float = 12, bottom: float = 14):
        super().__init__(orientation=orientation, unit="mm", format="A4")
        self.set_auto_page_break(auto=True, margin=bottom)
        self.set_margins(margin, margin, margin)
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))
        self.add_font("CJK", "", str(font_path("NotoSansCJKkr-Regular")))
        self.add_font("CJK", "B", str(font_path("NotoSansCJKkr-Bold")))
        self.set_fallback_fonts(["CJK"])
        self.unicode = True
        self.cjk = True
        self.body = "Body"

    def clean(self, value) -> str:
        s = "" if value is None else str(value)
        s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        s = "".join(ch if ch == "\n" or ord(ch) >= 32 else " " for ch in s)
        return s if self.unicode else s.encode("latin-1", "replace").decode("latin-1")
