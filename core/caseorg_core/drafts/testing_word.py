"""A synthetic Word file holding every structure a legal draft can carry (fidelity tests). Invented text only.

Pure python-docx and XML, no Django: ``python -m caseorg_core.drafts.testing_word out.docx`` writes the file for the
browser check (tests/acceptance/word-fidelity.mjs).
"""

from __future__ import annotations

import base64
import io
import sys

import docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt
from lxml import etree

W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
CT_COMMENTS_EX = "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"
RT_COMMENTS_EX = "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"
PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQMQ4AAACgAFXhPPJLAAAAAElFTkSuQmCC"
)

TITLE = "Statement of facts (synthetic)"
KOREAN = "원고는 2024년 5월 3일 승인 요청이 보류 중이었다고 주장한다."
KOREAN_FONT = "Batang"
FOOTNOTES = ("First footnote.", "Second footnote, 각주 내용.", "Footnote in the last section.")
ENDNOTES = ("First endnote.", "Second endnote, 미주 내용.")
PARAGRAPHS = (  # text, level, number shown
    ("The parties met in March.", 0, "1."),
    ("They agreed on a price.", 1, "(a)"),
    ("The price included tax.", 2, "(i)"),
    ("The price excluded delivery.", 2, "(ii)"),
    ("They agreed on a date.", 1, "(b)"),
    ("The delivery was late.", 0, "2."),
)
RESTARTED = (("Relief is sought.", 0, "1."), ("Damages are sought.", 1, "(a)"), ("Costs are sought.", 0, "2."))
KOREAN_LIST = (("첫째 항목", 0, "가."), ("둘째 항목", 0, "나."))
WHEN = "2026-12-01T10:00:00Z"


def _w(xml: str):
    """An element from markup with the w: prefix declared on it."""
    head, rest = xml.split(" ", 1) if " " in xml.split(">", 1)[0] else (xml.split(">", 1)[0].rstrip("/"), None)
    if rest is None:
        return parse_xml(f'{head} {nsdecls("w", "r")}{xml[len(head):]}')
    return parse_xml(f'{head} {nsdecls("w", "r")} {rest}')


def _run(text: str, props: str = "") -> str:
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _field(paragraph, code: str, shown: str) -> None:
    for xml in (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
        f'<w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>',
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>',
        f"<w:r><w:t>{shown}</w:t></w:r>",
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
    ):
        paragraph._p.append(_w(xml))


def _part(document, name: str, content_type: str, rel: str, root) -> None:
    part = Part(PackURI(f"/word/{name}"), content_type, etree.tostring(root), document.part.package)
    document.part.relate_to(part, rel)


# ------------------------------------------------------------------ the parts


def _styles(d) -> None:
    normal = d.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    fonts = normal.element.rPr.rFonts
    fonts.set(qn("w:eastAsia"), KOREAN_FONT)
    normal.element.rPr.append(_w('<w:lang w:val="en-CA" w:eastAsia="ko-KR"/>'))
    body = d.styles.add_style("Pleading Body", WD_STYLE_TYPE.PARAGRAPH)
    body.base_style = normal
    body.paragraph_format.space_after = Pt(9)
    body.paragraph_format.line_spacing = 1.5
    term = d.styles.add_style("Defined Term", WD_STYLE_TYPE.CHARACTER)
    term.font.bold = True


def _numbering(d) -> dict[str, int]:
    """Two abstract lists: legal levels (1. (a) (i)), used twice with a restart, and a Korean 가. 나. list."""
    root = d.part.numbering_part.element

    def level(i: int, fmt: str, text: str) -> str:
        left = 720 * (i + 1)
        return (f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{text}"/>'
                f'<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{left}" w:hanging="720"/></w:pPr></w:lvl>')

    legal = level(0, "decimal", "%1.") + level(1, "lowerLetter", "(%2)") + level(2, "lowerRoman", "(%3)")
    for abstract_id, levels in ((90, legal), (91, level(0, "ganada", "%1."))):
        first_num = root.find(qn("w:num"))
        first_num.addprevious(_w(
            f'<w:abstractNum w:abstractNumId="{abstract_id}"><w:multiLevelType w:val="multilevel"/>{levels}'
            "</w:abstractNum>"
        ))
    nums = {"legal": root.add_num(90), "restart": root.add_num(90), "korean": root.add_num(91)}
    for i in range(3):
        nums["restart"].add_lvlOverride(ilvl=i).add_startOverride(1)
    return {k: n.numId for k, n in nums.items()}


def _numbered(d, items, num_id: int) -> list:
    made = []
    for text, ilvl, _shown in items:
        p = d.add_paragraph(text, style="Pleading Body")
        num_pr = p._p.get_or_add_pPr().get_or_add_numPr()
        num_pr.get_or_add_ilvl().val = ilvl
        num_pr.get_or_add_numId().val = num_id
        made.append(p)
    return made


def _notes(d, kind: str, paragraphs, texts) -> None:
    """Real footnotes or endnotes, with their separators and styles of reference."""
    root = parse_xml(f'<w:{kind}s {nsdecls("w")}/>')
    for note_id, name in ((-1, "separator"), (0, "continuationSeparator")):
        root.append(_w(f'<w:{kind} w:type="{name}" w:id="{note_id}"><w:p><w:r><w:{name}/></w:r></w:p></w:{kind}>'))
    for note_id, (p, text) in enumerate(zip(paragraphs, texts, strict=True), 1):
        p._p.append(_w('<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
                       f'<w:{kind}Reference w:id="{note_id}"/></w:r>'))
        root.append(_w(
            f'<w:{kind} w:id="{note_id}"><w:p><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
            f"<w:{kind}Ref/></w:r>{_run(' ' + text)}</w:p></w:{kind}>"
        ))
    upper = kind.upper() + "S"
    _part(d, f"{kind}s.xml", getattr(CT, f"WML_{upper}"), getattr(RT, upper), root)
    d.settings.element.insert_element_before(
        _w(f'<w:{kind}Pr><w:{kind} w:id="-1"/><w:{kind} w:id="0"/></w:{kind}Pr>'),
        *(("w:endnotePr",) if kind == "footnote" else ()), "w:compat",
    )


def _tracked(d) -> None:
    """Insertion, deletion, formatting change, move, and a table row inserted under tracking."""
    who = f'w:author="Reviewer" w:date="{WHEN}"'
    p = d.add_paragraph("Tracked: ", style="Pleading Body")
    p._p.append(_w(f'<w:ins w:id="901" {who}>{_run("inserted words ")}</w:ins>'))
    p._p.append(_w(f'<w:del w:id="902" {who}><w:r><w:delText xml:space="preserve">deleted words </w:delText></w:r>'
                   "</w:del>"))
    p._p.append(_w(f'<w:r><w:rPr><w:b/><w:rPrChange w:id="903" {who}><w:rPr/></w:rPrChange></w:rPr>'
                   "<w:t>made bold</w:t></w:r>"))
    old = d.add_paragraph("Old place: ", style="Pleading Body")
    old._p.append(_w(f'<w:moveFromRangeStart w:id="904" {who} w:name="move1"/>'))
    old._p.append(_w(f'<w:moveFrom w:id="905" {who}>{_run("moved sentence")}</w:moveFrom>'))
    old._p.append(_w('<w:moveFromRangeEnd w:id="904"/>'))
    new = d.add_paragraph("New place: ", style="Pleading Body")
    new._p.append(_w(f'<w:moveToRangeStart w:id="906" {who} w:name="move1"/>'))
    new._p.append(_w(f'<w:moveTo w:id="907" {who}>{_run("moved sentence")}</w:moveTo>'))
    new._p.append(_w('<w:moveToRangeEnd w:id="906"/>'))


def _comments(d) -> None:
    p = d.add_paragraph("Paragraph with a reviewer comment.", style="Pleading Body")
    first = d.add_comment(p.runs, text="Check the date.", author="Reviewer", initials="RV")
    reply = d.add_comment(p.runs, text="날짜 확인함.", author="Writer", initials="WR")
    extended = etree.Element(f"{{{W15}}}commentsEx", nsmap={"w15": W15})
    parent = None
    for n, c in enumerate((first, reply), 1):
        para_id = f"0000A00{n}"
        c._comment_elm.set(qn("w:date"), WHEN)
        c._comment_elm.findall(qn("w:p"))[-1].set(f"{{{W14}}}paraId", para_id)
        ex = etree.SubElement(extended, f"{{{W15}}}commentEx")
        ex.set(f"{{{W15}}}paraId", para_id)
        if parent:
            ex.set(f"{{{W15}}}paraIdParent", parent)
        ex.set(f"{{{W15}}}done", "0")
        parent = parent or para_id
    _part(d, "commentsExtended.xml", CT_COMMENTS_EX, RT_COMMENTS_EX, extended)


def _table(d) -> None:
    t = d.add_table(rows=3, cols=3)
    t.style = "Table Grid"
    t.rows[0]._tr.get_or_add_trPr().append(_w("<w:tblHeader/>"))
    for c, text in zip(t.rows[0].cells, ("Date", "Event", "Amount"), strict=True):
        c.text = text
    t.cell(1, 0).merge(t.cell(2, 0)).text = "2024-05-03"
    t.cell(1, 1).text, t.cell(1, 2).text = "승인 요청 보류", "$1,250.00"
    t.cell(2, 1).merge(t.cell(2, 2)).text = "Merged cell"
    row = t.add_row()
    row.cells[0].text, row.cells[1].text, row.cells[2].text = "2024-06-01", "Added row", "$10.00"
    row._tr.get_or_add_trPr().append(_w(f'<w:ins w:id="908" w:author="Reviewer" w:date="{WHEN}"/>'))


def _references(d, target) -> None:
    """A bookmark on a numbered paragraph and the fields that point at it."""
    target._p.insert(1, _w('<w:bookmarkStart w:id="50" w:name="_Ref100000001"/>'))
    target._p.append(_w('<w:bookmarkEnd w:id="50"/>'))
    p = d.add_paragraph("See paragraph ", style="Pleading Body")
    _field(p, r"REF _Ref100000001 \r \h", "2")
    p.add_run(" on page ")
    _field(p, r"PAGEREF _Ref100000001 \h", "1")
    p.add_run(" and ")
    rid = d.part.relate_to("https://example.test/source", RT.HYPERLINK, is_external=True)
    p._p.append(_w(f'<w:hyperlink r:id="{rid}">{_run("the source")}</w:hyperlink>'))
    p.add_run(" or ")
    p._p.append(_w(f'<w:hyperlink w:anchor="_Ref100000001">{_run("the passage")}</w:hyperlink>'))
    caption = d.add_paragraph("Table ", style="Caption")
    caption._p.append(_w(r'<w:fldSimple w:instr=" SEQ Table \* ARABIC "><w:r><w:t>1</w:t></w:r></w:fldSimple>'))
    caption.add_run(": Events")


def _toc(d) -> None:
    p = d.add_paragraph()
    _field(p, r'TOC \o "1-2" \h \z \u', "Contents")


def _controls(d) -> None:
    d.element.body.insert_element_before(_w(
        '<w:sdt><w:sdtPr><w:alias w:val="Party"/><w:tag w:val="party"/><w:id w:val="4321"/></w:sdtPr><w:sdtContent>'
        f'<w:p><w:pPr><w:pStyle w:val="PleadingBody"/></w:pPr>{_run("Text in a content control.")}</w:p>'
        "</w:sdtContent></w:sdt>"
    ), "w:sectPr")


def _page_number(paragraph, before: str) -> None:
    paragraph.text = before
    _field(paragraph, "PAGE", "1")
    paragraph.add_run(" of ")
    _field(paragraph, "NUMPAGES", "3")


def build() -> bytes:
    d = docx.Document()
    d.core_properties.title = TITLE
    d.core_properties.author = "Synthetic Author"
    _styles(d)
    nums = _numbering(d)
    d.settings.odd_and_even_pages_header_footer = True

    first = d.sections[0]
    first.different_first_page_header_footer = True
    first.first_page_header.paragraphs[0].text = "FIRST HEADER 첫 쪽"
    first.header.paragraphs[0].text = "HEADER Synthetic v Example"
    first.even_page_header.paragraphs[0].text = "EVEN HEADER"
    for footer in (first.footer, first.first_page_footer, first.even_page_footer):
        _page_number(footer.paragraphs[0], "Page ")

    d.add_heading(TITLE, level=1)
    _toc(d)
    intro = d.add_paragraph("The buyer (the ", style="Pleading Body")
    intro.add_run("Buyer", style="Defined Term")
    intro.add_run(") ordered goods.\tTabbed.")
    numbered = _numbered(d, PARAGRAPHS, nums["legal"])
    _numbered(d, RESTARTED, nums["restart"])
    _numbered(d, KOREAN_LIST, nums["korean"])
    korean = d.add_paragraph(style="Pleading Body")
    run = korean.add_run(KOREAN)
    run.font.name = KOREAN_FONT
    run._r.rPr.rFonts.set(qn("w:eastAsia"), KOREAN_FONT)
    _references(d, numbered[-1])
    _table(d)
    _comments(d)
    _tracked(d)
    _controls(d)
    d.add_paragraph().add_run().add_picture(io.BytesIO(PIXEL), width=Inches(0.5))

    wide = d.add_section(WD_SECTION.NEW_PAGE)
    wide.orientation = WD_ORIENT.LANDSCAPE
    wide.page_width, wide.page_height = wide.page_height, wide.page_width
    wide.left_margin = wide.right_margin = Inches(0.75)
    wide.different_first_page_header_footer = False
    wide.header.is_linked_to_previous = wide.even_page_header.is_linked_to_previous = False
    wide.header.paragraphs[0].text = wide.even_page_header.paragraphs[0].text = "HEADER Schedule A"
    schedule = d.add_paragraph("Landscape schedule.", style="Pleading Body")

    last = d.add_section(WD_SECTION.NEW_PAGE)
    last.orientation = WD_ORIENT.PORTRAIT
    last.page_width, last.page_height = last.page_height, last.page_width
    last._sectPr.find(qn("w:pgMar")).addnext(_w('<w:pgNumType w:fmt="lowerRoman" w:start="1"/>'))
    closing = d.add_paragraph("Closing section after a section break.", style="Pleading Body")

    _notes(d, "footnote", (intro, korean, closing), FOOTNOTES)
    _notes(d, "endnote", (intro, schedule), ENDNOTES)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


if __name__ == "__main__":
    with open(sys.argv[1], "wb") as f:
        f.write(build())
