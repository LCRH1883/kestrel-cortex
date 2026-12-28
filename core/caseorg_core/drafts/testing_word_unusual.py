"""A second synthetic Word file: the less common structures court documents use (fidelity tests). Invented text only.

Each structure sits in its own paragraph, named by the text beside it, so a loss can be traced and each can be edited.
"""

from __future__ import annotations

import io
import sys

import docx
from docx.enum.section import WD_SECTION
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from .testing_word import PIXEL, _notes, _numbering, _run, _w

M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
SHAPE = (
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)
W14_NS = 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
EDITABLE = (  # the words in front of each structure; the browser check types after them
    "Checkbox line", "Dropdown line", "Text field line", "Equation line", "Symbol line", "Hyphen line", "Ruby line",
    "Emphasis line", "Text box line", "Custom mark line", "Leader line", "Page break line", "Nested field line",
    "Control line", "Position line", "Protected line", "Citation line", "Index line", "Tagged line", "Hidden line",
    "Right-to-left line", "Tick box line", "Old picture line", "Object line", "Link field line", "Shaded line",
)


WHO = 'w:id="{}" w:author="Reviewer" w:date="2026-12-01T10:00:00Z"'


def _text_box(text: str) -> str:
    inner = f"<w:p>{_run(text)}</w:p>"
    return (
        f'<w:r {SHAPE}><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        '<wp:inline><wp:extent cx="1828800" cy="457200"/><wp:docPr id="70" name="Text Box 1"/><a:graphic>'
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp>'
        '<wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1828800" cy="457200"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:ln w="6350"><a:solidFill><a:srgbClr val="000000"/>'
        f"</a:solidFill></a:ln></wps:spPr><wps:txbx><w:txbxContent>{inner}</w:txbxContent></wps:txbx><wps:bodyPr/>"
        "</wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice><mc:Fallback><w:pict>"
        f'<v:shape style="width:144pt;height:36pt"><v:textbox><w:txbxContent>{inner}</w:txbxContent></v:textbox>'
        "</v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>"
    )


def _form_field(name: str, kind: str, code: str, shown: str) -> str:
    return (
        f'<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="{name}"/><w:enabled/>{kind}</w:ffData>'
        f'</w:fldChar></w:r><w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{_run(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def _simple_field(code: str, shown: str) -> str:
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{_run(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


NESTED = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> IF </w:instrText></w:r>'
    + _simple_field("PAGE", "1")
    + '<w:r><w:instrText xml:space="preserve"> = 1 "first" "later" </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' + _run("first") + '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
)
INLINE = {
    "Checkbox line": _form_field(
        "Check1", '<w:checkBox><w:sizeAuto/><w:default w:val="1"/></w:checkBox>', "FORMCHECKBOX", ""),
    "Dropdown line": _form_field(
        "Drop1", '<w:ddList><w:listEntry w:val="Plaintiff"/><w:listEntry w:val="Defendant"/></w:ddList>',
        "FORMDROPDOWN", ""),
    "Text field line": _form_field("Text1", '<w:textInput><w:maxLength w:val="20"/></w:textInput>', "FORMTEXT", "typed"),
    "Equation line": f"<m:oMath {M}><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den>"
                     "</m:f></m:oMath>",
    "Symbol line": '<w:r><w:sym w:font="Wingdings" w:char="F0FE"/></w:r>',
    "Hyphen line": "<w:r><w:t>non</w:t><w:noBreakHyphen/><w:t>breaking</w:t><w:softHyphen/><w:t>soft</w:t></w:r>",
    "Ruby line": '<w:r><w:ruby><w:rubyPr><w:rubyAlign w:val="center"/><w:hps w:val="12"/><w:hpsRaise w:val="20"/>'
                 '<w:hpsBaseText w:val="24"/><w:lid w:val="ko-KR"/></w:rubyPr>'
                 f'<w:rt>{_run("원고")}</w:rt><w:rubyBase>{_run("原告")}</w:rubyBase></w:ruby></w:r>',
    "Emphasis line": _run("강조", '<w:em w:val="dot"/><w:spacing w:val="20"/><w:w w:val="90"/>'),
    "Text box line": _text_box("Inside the box 상자"),
    "Leader line": "<w:r><w:tab/><w:t>12</w:t></w:r>",
    "Page break line": '<w:r><w:br w:type="page"/><w:t>after the break</w:t></w:r>',
    "Nested field line": NESTED,
    "Control line": '<w:sdt><w:sdtPr><w:tag w:val="role"/><w:id w:val="99"/><w:dropDownList>'
                    '<w:listItem w:displayText="Plaintiff" w:value="p"/></w:dropDownList></w:sdtPr><w:sdtContent>'
                    f'{_run("Plaintiff")}</w:sdtContent></w:sdt>',
    "Position line": "<w:r><w:ptab w:relativeTo=\"margin\" w:alignment=\"right\" w:leader=\"none\"/></w:r>" + _run("right"),
    "Protected line": f'<w:permStart w:id="7" w:edGrp="everyone"/>{_run("open part")}<w:permEnd w:id="7"/>',
    "Citation line": _simple_field(
        r'TA \l "Synthetic v Example, 2020 TEST 1" \s "Synthetic" \c 1', ""),
    "Index line": _simple_field('XE "Synthetic entry"', ""),
    "Tagged line": f'<w:smartTag w:uri="urn:test" w:element="place">{_run("Sample Town")}</w:smartTag>'
                   f'<w:customXml w:uri="urn:test" w:element="name">{_run("Sample Name")}</w:customXml>',
    "Hidden line": _run("hidden words", "<w:vanish/>"),
    "Right-to-left line": f'<w:bdo w:val="rtl">{_run("turned")}</w:bdo>' + _run("mixed", '<w:rtl/><w:lang w:bidi="ar-SA"/>'),
    "Tick box line": f'<w:sdt {W14_NS}><w:sdtPr><w:id w:val="98"/><w14:checkbox><w14:checked w14:val="1"/>'
                     '<w14:checkedState w14:val="2612" w14:font="MS Gothic"/></w14:checkbox></w:sdtPr><w:sdtContent>'
                     f'{_run("☒")}</w:sdtContent></w:sdt>',
    "Old picture line": f'<w:r {SHAPE}><w:pict><v:rect style="width:60pt;height:20pt" fillcolor="#eeeeee"><v:textbox>'
                        f'<w:txbxContent><w:p>{_run("Old style box")}</w:p></w:txbxContent></v:textbox></v:rect>'
                        "</w:pict></w:r>",
    "Object line": f'<w:r {SHAPE} xmlns:o="urn:schemas-microsoft-com:office:office"><w:object w:dxaOrig="1440" '
                   'w:dyaOrig="720"><v:shape id="obj1" style="width:72pt;height:36pt"/></w:object></w:r>',
    "Link field line": _simple_field('HYPERLINK "https://example.test/field"', "linked words"),
    "Shaded line": _run("shaded", '<w:highlight w:val="yellow"/><w:shd w:val="clear" w:color="auto" w:fill="DDDDDD"/>'),
}


def build() -> bytes:
    d = docx.Document()
    nums = _numbering(d)
    d.add_heading("Unusual structures (synthetic)", level=1)
    made = {}
    for text in EDITABLE:
        p = made[text] = d.add_paragraph(text)
        p.add_run(" ")
        if text in INLINE:
            for node in list(_wrap(INLINE[text])):
                p._p.append(node)
    made["Leader line"]._p.get_or_add_pPr().append(
        _w('<w:tabs><w:tab w:val="right" w:leader="dot" w:pos="8640"/></w:tabs>'))
    boxed = d.add_paragraph("Bordered and shaded paragraph")
    boxed._p.get_or_add_pPr().append(_w('<w:pBdr><w:top w:val="single" w:sz="4" w:space="1" w:color="auto"/></w:pBdr>'))
    boxed._p.pPr.append(_w('<w:shd w:val="clear" w:color="auto" w:fill="EEEEEE"/>'))

    # A numbered paragraph whose mark is deleted under tracking, and one with a formatting change.
    deleted = d.add_paragraph("Deleted paragraph mark")
    deleted._p.get_or_add_pPr().append(
        _w('<w:rPr><w:del w:id="810" w:author="Reviewer" w:date="2026-12-01T10:00:00Z"/></w:rPr>'))
    changed = d.add_paragraph("Changed paragraph format")
    changed._p.get_or_add_pPr().append(_w('<w:jc w:val="center"/>'))
    changed._p.pPr.append(_w('<w:pPrChange w:id="811" w:author="Reviewer" w:date="2026-12-01T10:00:00Z"><w:pPr/>'
                             "</w:pPrChange>"))
    gone = d.add_paragraph()
    gone._p.append(_w(f'<w:del {WHO.format(814)}><w:r><w:delText>Whole paragraph deleted</w:delText></w:r></w:del>'))
    gone._p.get_or_add_pPr().append(_w(f"<w:rPr><w:del {WHO.format(815)}/></w:rPr>"))
    for text, code in (("Contents first entry", "begin"), ("Contents second entry", "end")):
        entry = d.add_paragraph()  # one field over two paragraphs, as Word writes a table of contents
        if code == "begin":
            for xml in ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
                        r'<w:r><w:instrText xml:space="preserve"> TOC \o "1-3" </w:instrText></w:r>',
                        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'):
                entry._p.append(_w(xml))
        entry._p.append(_w(_run(text)))
        if code == "end":
            entry._p.append(_w('<w:r><w:fldChar w:fldCharType="end"/></w:r>'))
    span = [d.add_paragraph(t) for t in ("Marked from here", "to here")]
    span[0]._p.insert(0, _w('<w:bookmarkStart w:id="60" w:name="Two_paragraphs"/>'))
    span[1]._p.append(_w('<w:bookmarkEnd w:id="60"/>'))
    rows = d.add_table(rows=3, cols=1)
    for i, text in enumerate(("Kept row", "Deleted row", "Cell changed row")):
        rows.cell(i, 0).text = text
    rows.rows[1]._tr.get_or_add_trPr().append(_w(f"<w:del {WHO.format(816)}/>"))
    deleted_cell = rows.cell(1, 0).paragraphs[0]._p
    deleted_cell.append(_w(f'<w:del {WHO.format(817)}><w:r><w:delText>struck</w:delText></w:r></w:del>'))
    rows.rows[2].cells[0]._tc.tcPr.append(_w(
        f'<w:tcPrChange {WHO.format(818)}><w:tcPr><w:tcW w:w="100" w:type="dxa"/></w:tcPr></w:tcPrChange>'))
    fixed = d.add_paragraph("Numbered in a list with a skipped start")
    num_pr = fixed._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val, num_pr.get_or_add_numId().val = 1, nums["legal"]

    outer = d.add_table(rows=1, cols=2)
    outer.style = "Table Grid"
    outer.cell(0, 0).text = "Outer cell"
    inner = outer.cell(0, 1).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "Nested cell"

    # Section settings: line numbers, page borders, columns, footnotes that restart in each section.
    two = d.add_section(WD_SECTION.CONTINUOUS)
    last = d.add_paragraph("Second section text")
    _notes(d, "footnote", (made["Custom mark line"], last), ("Note with its own mark.", "Restarted note."))
    ref = next(made["Custom mark line"]._p.iter(qn("w:footnoteReference")))
    ref.set(qn("w:customMarkFollows"), "1")
    ref.addnext(_w("<w:t>*</w:t>"))
    for section in (d.sections[0], two):
        margins = section._sectPr.find(qn("w:pgMar"))
        margins.addnext(_w('<w:lnNumType w:countBy="5" w:restart="newPage"/>'))
        margins.addnext(_w('<w:pgBorders w:offsetFrom="page"><w:left w:val="double" w:sz="4" w:space="24" '
                           'w:color="auto"/></w:pgBorders>'))
        first = section._sectPr.find(qn("w:type"))
        first = first if first is not None else section._sectPr.find(qn("w:pgSz"))
        first.addprevious(_w('<w:footnotePr><w:numRestart w:val="eachSect"/></w:footnotePr>'))
    two._sectPr.find(qn("w:cols")).set(qn("w:num"), "2")
    header = d.sections[0].header.paragraphs[0]
    header.text = "HEADER with a picture"
    header.add_run().add_picture(io.BytesIO(PIXEL))
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _wrap(xml: str):
    return parse_xml(f'<w:p {nsdecls("w", "r", "wp", "a", "pic")}>{xml}</w:p>')


if __name__ == "__main__":
    with open(sys.argv[1], "wb") as f:
        f.write(build())
