"""Citation links in Markdown and Word: no database."""

import io

import docx
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from caseorg_legal.lawcite import links


def test_markdown_inline_reference_html_and_code():
    md = (
        "As held in [*Bhasin v Hrynew*, 2014 SCC 71 at para 93](/c/C1/authorities?id=6&pin=5), good faith applies.\n"
        "See also [\\[2008\\] 1 SCR 157](</c/C1/authorities?id=3> \"Juman\") and [the Code][cc].\n"
        "An image ![x](/c/C1/authorities?id=9) is not a link. `[code](/c/C1/authorities?id=8)` is code.\n"
        "<a href=\"/c/C1/legislation?section=20107\">s <em>718.1</em></a>\n\n"
        "```\n[fenced](/c/C1/authorities?id=7)\n```\n\n"
        "[cc]: /c/C1/legislation?section=20099 \"Criminal Code\"\n"
        "Nested [outer [inner](/c/C1/authorities?id=4) text] and [plain](https://example.invalid/a).\n"
    )
    got = [(l.href, l.text) for l in links.markdown_links(md)]
    assert got == [
        ("/c/C1/authorities?id=6&pin=5", "Bhasin v Hrynew, 2014 SCC 71 at para 93"),
        ("/c/C1/authorities?id=3", "[2008] 1 SCR 157"),
        ("/c/C1/legislation?section=20099", "the Code"),
        ("/c/C1/legislation?section=20107", "s 718.1"),
        ("/c/C1/authorities?id=4", "inner"),
        ("https://example.invalid/a", "plain"),
    ]


def test_markdown_shortcut_and_collapsed_reference():
    md = "[Bhasin] and [Code][] here.\n\n[bhasin]: /c/C1/authorities?id=6\n[code]: /c/C1/legislation?inst=245\n"
    assert [(l.href, l.text) for l in links.markdown_links(md)] == [
        ("/c/C1/authorities?id=6", "Bhasin"), ("/c/C1/legislation?inst=245", "Code"),
    ]


@pytest.mark.parametrize("href,expected", [
    ("/c/C1/authorities?id=6", ("case", "C1", "6", "", "", "", False)),
    ("/c/C1/authorities?id=6&pin=5", ("case", "C1", "6", "5", "", "", False)),
    ("http://localhost:5173/c/C2/authorities?pin=5&id=6", ("case", "C2", "6", "5", "", "", False)),
    ("/c/C1/authorities?id=6&toa=1", ("case", "C1", "6", "", "", "", True)),
    ("/c/C1/legislation?section=20107", ("legislation", "C1", "", "", "20107", "", False)),
    ("/c/C1/legislation?inst=245&toa=1", ("legislation", "C1", "", "", "", "245", True)),
    ("/c/C1/authorities?id=abc", ("case", "C1", "abc", "", "", "", False)),
    ("/c/C1/authorities", None),
    ("/c/C1/authorities?tab=arguments&arg=3", None),
    ("/c/C1/legislation?q=fraud", None),
    ("/c/C1/drafts/4", None),
    ("https://www.canlii.org/en/ca/scc/doc/2014/2014scc71/2014scc71.html", None),
    ("mailto:x@example.invalid", None),
])
def test_classify(href, expected):
    ref = links.classify(href)
    if expected is None:
        assert ref is None
    else:
        assert (ref.kind, ref.code, ref.authority, ref.pin, ref.section, ref.inst, ref.toa) == expected


def _hyperlink(paragraph, url: str, text: str):
    rid = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), rid)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    r.append(t)
    h.append(r)
    paragraph._p.append(h)


def _field(paragraph, url: str, text: str):
    def run(*children):
        r = OxmlElement("w:r")
        for c in children:
            r.append(c)
        paragraph._p.append(r)

    def fld(kind):
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), kind)
        return el

    instr = OxmlElement("w:instrText")
    instr.text = f' HYPERLINK "{url}" '
    shown = OxmlElement("w:t")
    shown.text = text
    run(fld("begin"))
    run(instr)
    run(fld("separate"))
    run(shown)
    run(fld("end"))


def test_docx_hyperlinks_and_fields():
    d = docx.Document()
    p = d.add_paragraph("As held in ")
    _hyperlink(p, "/c/C1/authorities?id=6&pin=5", "Bhasin v Hrynew, 2014 SCC 71 at para 93")
    p2 = d.add_paragraph("See ")
    _field(p2, "/c/C1/legislation?section=20107", "Criminal Code, s 718.1")
    buf = io.BytesIO()
    d.save(buf)
    got = [(l.href, l.text) for l in links.docx_links(buf.getvalue())]
    assert got == [
        ("/c/C1/authorities?id=6&pin=5", "Bhasin v Hrynew, 2014 SCC 71 at para 93"),
        ("/c/C1/legislation?section=20107", "Criminal Code, s 718.1"),
    ]


def test_docx_not_a_zip():
    assert links.docx_links(b"not a docx") == []
