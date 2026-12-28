"""Synthetic saved pages and archive members, including content which must not become law text."""

import pytest

from .parser import ParseError, parse_instrument
from .provincial_parsers import is_repealed, parse_upload


def _read(page, name="sample.html"):
    data = page.encode() if isinstance(page, str) else page
    return parse_upload(data, name, kind="act", code="SYN")


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp949"])
@pytest.mark.parametrize("name", ["example.html", "example.xml"])
def test_saved_xhtml_keeps_visible_labels_and_text(encoding, name):
    declared = "EUC-KR" if encoding == "cp949" else encoding
    page = f"""<?xml version="1.0" encoding="{declared}"?>
    <html xmlns="http://www.w3.org/1999/xhtml"><head><meta charset="{declared}"/></head>
    <body><div hidden=""><p class="section-e">1 Unpublished</p></div>
    <p class="layout headnote-e">Records</p>
    <p class="layout section-e"><a name="entry"/><strong>2.1</strong>(1) 반납 <b>7</b> days.
    <span class="history citation-e">Old reference</span></p>
    <p class="layout paragraph-f">Wrong copy</p>
    <div style="display:none !important"><p class="section-e">3 Draft</p></div>
    <p class="section-e">4(1) File within <b>10</b> days.</p></body></html>"""
    uploaded = _read(page.encode(encoding), name)
    assert uploaded.structured and uploaded.detected == "ontario_html"
    assert [(s.label, s.heading, s.text) for s in uploaded.parsed.sections] == [
        ("2.1", "Records", "(1) 반납 7 days."), ("4", "", "(1) File within 10 days."),
    ]
    assert uploaded.parsed.sections[0].anchor == "entry"


def test_generic_page_excludes_hidden_sections_and_separates_cells():
    law = _read("""<p hidden>1 Archive</p><p>2 Records<span hidden> omitted</span> required.</p>
        <table><tr><th>Type</th><th>Days</th></tr><tr><td>Books</td><td>10</td></tr></table>
        <p style="visibility:hidden">3 No longer visible</p>""").parsed
    assert [s.label for s in law.sections] == ["2"]
    assert law.sections[0].text.splitlines() == ["Records required.", "Type | Days", "Books | 10"]


@pytest.mark.parametrize("text", ["Spent fuel is stored here.", "Revoked licences remain on file.",
                                  "Repealed provisions include this section.", "[Spent fuel may be stored.]"])
def test_live_sentences_are_not_repeal_markers(text):
    assert not is_repealed(text)


@pytest.mark.parametrize("text", ["Spent.", "Revoked:", "[Repealed 2099-1-1.]", "Repealed, 2099, c. 2."])
def test_explicit_markers(text):
    assert is_repealed(text)


def test_utf16_xml_keeps_sections_and_rejects_entities_and_binary():
    page = '<?xml version="1.0" encoding="UTF-16"?><items><p>1 Écrit</p><p>2 완료</p></items>'
    assert [s.text for s in _read(page.encode("utf-16"), "law.xml").parsed.sections] == ["Écrit", "완료"]
    with pytest.raises(ParseError, match="entities"):
        _read(('<!DOCTYPE law [<!ENTITY name "text">]><law>1 &name;</law>').encode("utf-16"), "law.xml")
    with pytest.raises(ParseError, match="binary"):
        _read("<p>1 \x00</p>".encode("utf-16"))


@pytest.mark.parametrize("namespace", ["", ' xmlns="urn:test-statute"'])
def test_duplicate_labels_fit_the_library_and_preserve_order(namespace):
    label = "1234" * 20
    blocks = "".join(f"<Section><Label>{label}</Label><Text>Rule {i}</Text></Section>" for i in range(12))
    xml = f"<Statute{namespace}><Identification/><Body>{blocks}</Body></Statute>".encode()
    sections = parse_instrument(xml, kind="act", code="SYN").sections
    assert [s.text for s in sections] == [f"Rule {i}" for i in range(12)]
    assert sections[0].label == label and sections[-1].label.endswith(" (12)")
    assert len({s.label for s in sections}) == 12 and max(len(s.label) for s in sections) == 80


def test_table_years_and_amounts_are_not_section_numbers_or_headings():
    law = _read("""<p>1 Records.</p><table><tr><th>Year</th><th>Amount</th></tr>
                  <tr><td>2024</td><td>100</td></tr><tr><td>2025</td><td>110</td></tr></table>
                  <p>2 Retention.</p>""").parsed
    assert [(s.label, s.heading, s.text) for s in law.sections] == [
        ("1", "", "Records.\nYear | Amount\n2024 | 100\n2025 | 110"), ("2", "", "Retention."),
    ]


def test_saved_page_table_with_paragraphs_in_cells_keeps_the_row_together():
    law = _read("""<p>1 Records.</p><table><tr><td><p>2023</p></td>
        <td><p>Entry</p><p>Continued</p></td></tr></table><p>2 Storage.</p>""").parsed
    assert [s.text for s in law.sections] == ["Records.\n2023 | Entry Continued", "Storage."]


def test_numbered_bc_regulation_preserves_path_scope_and_leading_paragraph_labels():
    raw = b"""<regulation xmlns="urn:gov.bc.ca:test"><regnum>123/99</regnum><deposited>Yesterday</deposited>
      <content><part><num>1</num><text>Records</text><division><num>2</num><text>Receipts</text>
      <section><num>1</num><subsection><num>1</num><table><row><cell>Goods</cell><cell>Fee</cell></row>
      </table></subsection></section></division><section><num>2</num><text>Outside division.</text></section>
      </part><section><num>3</num><text>Outside part.</text></section></content></regulation>"""
    law = parse_upload(raw, "test.xml", kind="regulation", code="R").parsed
    assert law.citation == "123/99"
    assert [s.path for s in law.sections] == ["Part 1 — Records › Division 2 — Receipts", "Part 1 — Records", ""]
    assert law.sections[0].text == "(1)\nGoods | Fee"
    with pytest.raises(ParseError, match="regulation"):
        _read(raw, "sample.xml")


def test_unsupported_or_incomplete_numbered_body_is_not_a_partial_replacement():
    with pytest.raises(ParseError, match="label"):
        parse_instrument(b"""<Statute><Identification/><Body><Section><Label>1</Label><Text>OK.</Text></Section>
            <Section><Text>Unnumbered.</Text></Section></Body></Statute>""", kind="act", code="T")
    with pytest.raises(ParseError, match="number"):
        _read(b"""<act xmlns="urn:gov.bc.ca:test"><content><section><num>1</num><text>OK.</text></section>
            <section><text>Unnumbered.</text></section></content></act>""", "law.xml")
