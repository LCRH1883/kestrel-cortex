"""Drawing the exhibit copy of chat messages (plan C7c): a fixed A4 PDF.

``render(doc)`` takes the plain data ``chat_exhibit.build`` gathered and returns the PDF bytes and its page count.
Nothing here reads the database or decides what may be printed.

Every page is of exactly one source chat and repeats, at the top, that chat's evidence label and version, the sha256
of its original file, the reading (parse) used, the timezone its times were read in and the clock correction. A
second chat starts on a new page. Each message is printed with its number and its line numbers in the original.
A translation is printed under its message and always says what it is: "Translation · how it was made · checked or
not", and "machine translation, not certified" for an AI's. Photos are printed small with where the file is kept
and its sha256; other files are listed. Fonts are those of the comparison report (``chats.services.pdf_base``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from caseorg_core.chats.services.pdf_base import ChatPdf

PHOTO_HEIGHT = 30.0  # mm
INDENT = 4.0
GREY = (95, 95, 95)


@dataclass
class MediaLine:
    name: str
    kind: str  # photo | audio | video | other
    kind_label: str
    size: int
    sha256: str
    where: str  # "part of EV-0123 (chat)" or "EV-0456 (its own evidence item)"
    picture: str | None = None  # path of a small JPEG for a photo, when one could be made
    note: str = ""  # why there is no picture, in words
    # A checked transcript of a voice note or video, already labelled: {"label": "...", "text": "..."}.
    transcript: dict | None = None
    # The chosen layer's approved translation of that transcript, already labelled: {"label": "...", "text": "..."}.
    transcript_translation: dict | None = None


@dataclass
class MessageLine:
    seq: int
    lines: tuple[int, int]
    when: str
    sender: str
    marks: list[str]  # "edited", "Attachment", "System" ...
    text: str
    notes: list[str] = field(default_factory=list)
    translation: dict | None = None  # {"label": "...", "text": "..."}
    media: list[MediaLine] = field(default_factory=list)


@dataclass
class Section:
    label: str
    version: int
    title: str
    platform: str
    file_name: str
    sha256: str
    generation: int
    parser: str
    profile: str
    timezone: str
    offset: str  # the clock correction in words
    span: str  # "messages 4–9"
    layer: str  # the translation printed, in words, or ""
    messages: list[MessageLine] = field(default_factory=list)


@dataclass
class ExhibitDoc:
    title: str
    case_label: str
    made_at: datetime
    made_by: str
    excerpt: str  # "Excerpt 12 “Budget morning”, 2024-10-13 10:00 to 10:30 UTC", or ""
    sections: list[Section] = field(default_factory=list)
    translations: bool = False
    transcripts: str = "Voice notes and videos are listed; no transcript is printed."


class _Exhibit(ChatPdf):
    def __init__(self, doc: ExhibitDoc):
        super().__init__(orientation="P", margin=14, bottom=16)
        self.doc = doc
        self.section: Section | None = None

    def header(self):
        s = self.section
        if s is None:
            return
        self.set_text_color(0, 0, 0)
        self.set_font(self.body, "B", 8)
        self.cell(0, 4, self.clean(f"{s.label} version {s.version} · {s.platform} · exhibit copy of {s.span}"),
                  new_x="LMARGIN", new_y="NEXT")
        self.set_font(self.body, "", 7)
        self.cell(0, 3.4, self.clean(f"Original file sha256 {s.sha256}"), new_x="LMARGIN", new_y="NEXT")
        self.cell(0, 3.4, self.clean(f"Reading {s.generation} (parser {s.parser}, format {s.profile}) · times read in "
                                     f"{s.timezone} · clock correction: {s.offset}"), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(120, 120, 120)
        self.line(self.l_margin, self.get_y() + 1, self.w - self.r_margin, self.get_y() + 1)
        self.ln(3.5)

    def footer(self):
        self.set_y(-11)
        self.set_font(self.body, "", 7)
        self.set_text_color(*GREY)
        made = self.doc.made_at.strftime("%Y-%m-%d %H:%M UTC")
        self.cell(0, 5, self.clean(f"Exhibit copy of chat messages · made {made} · page {self.page_no()} of {{nb}}"),
                  align="C")
        self.set_text_color(0, 0, 0)

    def words(self, text: str, size: float = 9, style: str = "", indent: float = 0, height: float | None = None,
              grey: bool = False):
        self.set_font(self.body, style, size)
        if grey:
            self.set_text_color(*GREY)
        self.set_x(self.l_margin + indent)
        self.multi_cell(self.epw - indent, height or size * 0.5, self.clean(text), align="L",
                        new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0, 0, 0)


def _cover(pdf: _Exhibit, doc: ExhibitDoc) -> None:
    pdf.words(doc.title, 13, "B", height=6.5)
    made = doc.made_at.strftime("%Y-%m-%d %H:%M UTC")
    pdf.words(f"Case: {doc.case_label}. Made {made} by {doc.made_by or 'unknown'}."
              + (f" {doc.excerpt}." if doc.excerpt else ""), 8.5)
    if len(doc.sections) > 1:
        pdf.words(f"{len(doc.sections)} chats, each printed in its own part and in its own order:", 8.5)
    for s in doc.sections:
        pdf.words(f"{s.label} version {s.version}: {s.title or s.file_name} · {s.platform} · {s.span} "
                  f"({len(s.messages)} printed) · file “{s.file_name}” · sha256 {s.sha256}"
                  + (f" · {s.layer}" if s.layer else ""), 8, indent=INDENT if len(doc.sections) > 1 else 0)
    fonts = "" if pdf.cjk else (" This computer has no font for Korean, Chinese or Japanese, so such text prints as "
                                "empty boxes.")
    pdf.words(
        "How to read this copy: each message is printed as the chat's reading has it, with its number in the export "
        "and its line numbers in the original file named at the top of the page, so it can be checked against that "
        "file (sha256 above). Times are the exporting device's clock as written, in the timezone stated; the time in "
        "UTC follows. "
        + ("A translation is printed under its message and is labelled as one; it is never the original. "
           if doc.translations else "No translation is printed. ")
        + f"{doc.transcripts} Photos are printed small; every file is given with where it is kept and its sha256. "
        "Characters the fonts can't show (emoji, for instance) print as empty boxes; the original keeps them." + fonts,
        7.5, grey=True)
    pdf.ln(2)


def _media(pdf: _Exhibit, f: MediaLine) -> None:
    if f.picture:
        if pdf.will_page_break(PHOTO_HEIGHT + 8):
            pdf.add_page()
        try:
            pdf.image(f.picture, x=pdf.l_margin + INDENT, h=PHOTO_HEIGHT)
        except Exception:  # noqa: BLE001 - a picture that can't be drawn is said, the file is still listed
            f = MediaLine(**{**f.__dict__, "picture": None, "note": "the picture could not be printed"})
    what = "Photo" if f.kind == "photo" else f.kind_label
    pdf.words(f"{what}: {f.where}, file {f.name} · {f.size:,} bytes · sha256 {f.sha256}"
              + (f" · {f.note}" if f.note else ""), 7, indent=INDENT, grey=True)
    if f.transcript:  # C7f: printed only when a checked transcript was chosen
        pdf.words(f.transcript["label"], 7, "B", indent=INDENT * 2)
        pdf.words(f.transcript["text"], 8.5, indent=INDENT * 2)
    if f.transcript and f.transcript_translation:  # C7f: only an approved translation of the text printed above
        pdf.words(f.transcript_translation["label"], 7, "B", indent=INDENT * 3, grey=True)
        pdf.words(f.transcript_translation["text"], 8.5, indent=INDENT * 3)


def _message(pdf: _Exhibit, m: MessageLine) -> None:
    if pdf.will_page_break(13):  # keep the heading of a message with its first line
        pdf.add_page()
    lines = f"line {m.lines[0]}" if m.lines[0] == m.lines[1] else f"lines {m.lines[0]}–{m.lines[1]}"
    head = f"Message {m.seq} · {lines} · {m.when} · {m.sender or '(no sender)'}"
    pdf.words(head + "".join(f" · {x}" for x in m.marks), 8, "B", height=4.2)
    if m.text:
        pdf.words(m.text, 9, indent=INDENT, height=4.6)
    for note in m.notes:
        pdf.words(note, 7, indent=INDENT, grey=True)
    if m.translation:
        pdf.words(m.translation["label"], 7, "B", indent=INDENT * 2, grey=True)
        pdf.words(m.translation["text"], 9, indent=INDENT * 2, height=4.6)
    for f in m.media:
        _media(pdf, f)
    pdf.ln(1.6)


def render(doc: ExhibitDoc) -> tuple[bytes, int]:
    pdf = _Exhibit(doc)
    pdf.alias_nb_pages()
    pdf.set_creation_date(doc.made_at)
    pdf.set_title(doc.title)
    pdf.set_creator("Cortex Case")
    for i, section in enumerate(doc.sections):
        pdf.section = section
        pdf.add_page()
        if i == 0:
            _cover(pdf, doc)
        if len(doc.sections) > 1:
            pdf.words(f"{section.label} version {section.version}: {section.title or section.file_name}, "
                      f"{section.span}", 10, "B", height=5.5)
        if not section.messages:
            pdf.words("No message of this chat is in the excerpt.", 8.5)
        for m in section.messages:
            _message(pdf, m)
    data = bytes(pdf.output())
    return data, pdf.pages_count
