"""Provincial parsers on trimmed real samples (Ontario e-Laws JSON, A2AJ text) and a BC fixture. No network."""

import json

import pytest

from .conftest import fixture_bytes
from .parser import ParseError
from .provincial_parsers import (
    MAX_UPLOAD_BYTES, parse_bclaws, parse_ontario, parse_ontario_sitemap, parse_upload, split_plain_text,
)


def _by_label(parsed):
    return {s.label: s for s in parsed.sections}


# ------------------------------------------------------------------ Ontario


def test_ontario_statute_metadata_labels_and_headnotes():
    law = parse_ontario(fixture_bytes("on_statute_02l24.json"), kind="act", ref="02l24")
    p = law.parsed
    assert p.code == "02l24" and p.kind == "act"
    assert p.short_title == "Limitations Act, 2002"
    assert p.citation == "S.O. 2002, c. 24, Sched. B"
    assert str(law.currency_date) == "2024-12-04"
    # Labels come from the section's own number text, not the BK bookmark (BK5 is section 4, BK6 is section 5).
    assert [s.label for s in p.sections] == ["1", "2", "3", "5", "10", "22", "25-49", "Schedule"]
    s = _by_label(p)
    assert s["5"].anchor == "BK6"
    assert s["2"].heading == "Application" and s["5"].heading == "Discovery"
    assert s["1"].path == "Definitions and Application" and s["5"].path == "Basic Limitation Period"
    assert s["Schedule"].heading == "(Section 19)" and s["Schedule"].path == ""


def test_ontario_subsections_paragraphs_definitions_and_no_amendment_citations():
    s = _by_label(parse_ontario(fixture_bytes("on_statute_02l24.json"), kind="act", ref="02l24").parsed)
    assert s["2"].text.splitlines()[0] == "(1) This Act applies to claims pursued in court proceedings other than,"
    assert "  (a) proceedings to which the Real Property Limitations Act applies;" in s["2"].text
    # a subsection headnote stays in the text, above its subsection
    assert "Exception, aboriginal rights\n(2) Proceedings referred to" in s["2"].text
    assert "    (i) that the injury, loss or damage had occurred," in s["5"].text
    assert "  “assault” includes a battery; (“voies de fait”)" in s["1"].text
    # amendment history (citation spans, "Section Amendments" footnotes) is left out
    for sec in s.values():
        assert "Sched. B, s." not in sec.text
        assert "Section Amendments" not in sec.text
        assert not sec.text.rstrip().endswith(";") or sec.label == "1"
    assert s["10"].repealed and s["10"].text == "Repealed."
    assert not s["25-49"].repealed and s["25-49"].text.startswith("Omitted")
    # a pending amendment note is kept, with its reference
    assert "Note: On a day to be named by proclamation" in s["22"].text and "(See: 2023, c. 23" in s["22"].text
    assert "Act | Provision" in s["Schedule"].text and "Arbitration Act, 1991 | subsection 52 (3)" in s["Schedule"].text


def test_ontario_regulation_classes_paths_and_tariff():
    law = parse_ontario(fixture_bytes("on_regulation_900194.json"), kind="regulation", ref="900194")
    p = law.parsed
    assert p.citation == "R.R.O. 1990, Reg. 194" and p.short_title == "RULES OF CIVIL PROCEDURE"
    assert "Courts of Justice Act" in p.long_title
    s = _by_label(p)
    assert list(s)[:3] == ["1.01", "1.02", "1.03"]
    assert s["1.01"].heading == "Citation"
    assert s["1.01"].path == "GENERAL MATTERs › RULE 1 CITATION, APPLICATION AND INTERPRETATION"
    assert s["1.01"].text.splitlines()[:2] == ["Title", "(1) These rules may be cited as the Rules of Civil Procedure."]
    assert "  (a) all the provisions identified" in s["1.01"].text
    assert "    (i) subrules (for example, subrule 1.01 (2))," in s["1.01"].text
    assert "O. Reg." not in s["1.01"].text and " ;" not in s["1.02"].text
    assert "Tariff A" in s and "PART I — Fees" in s["Tariff A"].text


@pytest.mark.parametrize("doc, message", [
    ({"title": "x"}, "missing 'content'"),
    ({"content": 5, "title": "x"}, "unexpected 'content'"),
    ({"content": "<p class='section'><b>1 </b>Hi</p>"}, "missing 'title'"),
    ([1, 2], "JSON object"),
])
def test_ontario_unexpected_json_is_a_clear_error(doc, message):
    with pytest.raises(ParseError, match=message):
        parse_ontario(json.dumps(doc).encode(), kind="act", ref="x")
    with pytest.raises(ParseError, match="JSON"):
        parse_ontario(b"<html>not json</html>", kind="act", ref="x")


def test_ontario_sitemaps():
    rows = parse_ontario_sitemap(fixture_bytes("on_sitemap_statute.xml"), kind="act")
    by_ref = {r["ref"]: r for r in rows}
    assert "zz" not in by_ref  # a URL that is not ontario.ca/laws is ignored
    lim = by_ref["02l24"]
    assert lim["title"] == "Limitations Act, 2002" and lim["citation"] == "S.O. 2002, c. 24, Sched. B"
    assert lim["official_url"] == "https://www.ontario.ca/laws/statute/02l24" and str(lim["currency_date"]) == "2024-12-04"
    assert by_ref["92c06"]["title"] == "Class Proceedings Act, 1992"
    regs = parse_ontario_sitemap(fixture_bytes("on_sitemap_regulation.xml"), kind="regulation")
    # live regulation entries carry only the (uppercase) title; the citation comes with the import
    assert regs[0]["ref"] == "900194" and regs[0]["title"] == "RULES OF CIVIL PROCEDURE" and regs[0]["citation"] == ""
    with pytest.raises(ParseError, match="entities"):
        parse_ontario_sitemap(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><urlset>&a;</urlset>', kind="act")


# ------------------------------------------------------------------ BC Laws (fixture built from the documented names)


def test_bclaws_xml():
    p = parse_bclaws(fixture_bytes("bc_12013_01.xml"), code="12013_01")
    assert p.kind == "act" and p.short_title == "Limitation Act" and p.citation == "SBC 2012, c. 13"
    s = _by_label(p)
    assert list(s) == ["1", "2", "6", "7", "Schedule"]
    assert s["1"].heading == "Definitions"
    assert s["1"].path == "Part 1 — Interpretation › Division 1 — Definitions"
    assert "  “claim” means a claim to remedy" in s["1"].text
    assert s["2"].text.splitlines() == [
        "(1) This Act does not apply to the following court proceedings:",
        "  (a) an appeal;",
        "  (b) a judicial review application;",
        "    (i) an illustrative subparagraph.",
        "(2) This Act does not apply to court proceedings based on existing aboriginal and treaty rights.",
    ]
    assert "en. 2012" not in s["2"].text  # historical notes are left out
    assert s["6"].path == "Part 2 — Basic Limitation Period"
    assert s["7"].repealed and not s["6"].repealed
    assert s["Schedule"].text == "Illustrative schedule text."
    with pytest.raises(ParseError, match="Unexpected BC Laws document"):
        parse_bclaws(b"<html/>", code="x")
    with pytest.raises(ParseError, match="entities"):
        parse_bclaws(b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><act>&x;</act>', code="x")


# ------------------------------------------------------------------ plain text heuristics


def test_a2aj_text_heuristic_split():
    raw = json.loads(fixture_bytes("a2aj_law_sbc_2012_c13.json"))["results"][0]
    p = split_plain_text(raw["unofficial_text_en"], kind="act", code="12013_01",
                         skip_lines=(raw["name_en"], raw["citation_en"]))
    s = _by_label(p)
    assert list(s)[:3] == ["1", "2", "6"]
    assert s["1"].heading == "Definitions"
    assert s["1"].path == "Part 1 — Interpretation › Division 1 — Definitions"
    assert "“claim” means a claim" in s["1"].text
    assert s["2"].text.splitlines()[0].startswith("(1) This Act does not apply")
    assert "  (a) an appeal;" in s["2"].text
    assert s["6"].heading == "Basic limitation period" and s["6"].path.startswith("Part 2")
    assert list(s)[-1] == "47" and s["47"].path == "Part 6 — General"
    assert "Preamble" not in s  # the title and citation lines are not a section


def test_plain_text_numbers_must_increase_and_dot_form():
    text = "\n".join([
        "Limitation periods",
        "6. A claim must be brought within 2 years.",
        "Rules",
        "7 (1) The following rules apply:",
        "1. If the claim was not discovered, this Act applies.",
        "2. If it was discovered, there is no limitation period.",
        "(2) Despite subsection (1), the court may extend it.",
        "8.1 This section was added.",
    ])
    s = _by_label(split_plain_text(text, kind="act", code="x"))
    assert list(s) == ["6", "7", "8.1"]
    assert s["6"].heading == "Limitation periods" and s["6"].text == "A claim must be brought within 2 years."
    assert s["7"].heading == "Rules"
    assert "1. If the claim was not discovered" in s["7"].text and "(2) Despite" in s["7"].text
    with pytest.raises(ParseError):
        split_plain_text("   \n  ", kind="act", code="x")


# ------------------------------------------------------------------ uploads


def test_upload_recognises_ontario_page_and_falls_back_to_heuristics():
    content = json.loads(fixture_bytes("on_statute_02l24.json"))["content"]
    page = f"<html><head><script>alert(1)</script></head><body>{content}</body></html>".encode()
    up = parse_upload(page, "limitations.html", kind="act", code="S.O. 2002, c. 24")
    assert up.structured and up.detected == "ontario_html"
    assert [s.label for s in up.parsed.sections][:3] == ["1", "2", "3"]

    page = (b"<html><body><h1>Limitations Act</h1><h4>Definitions</h4><p>1 In this Act,</p>"
            b"<p>(a) claim means a claim;</p><h4>Limitation periods</h4><p>3(1) Subject to section 11, ...</p>"
            b"<script>document.write('6 not a section')</script></body></html>")
    up = parse_upload(page, "ab.htm", kind="act", code="RSA 2000, c L-12", skip_lines=("Limitations Act",))
    assert not up.structured and up.detected == "plain_text"
    s = _by_label(up.parsed)
    assert list(s) == ["1", "3"] and s["1"].heading == "Definitions" and s["3"].heading == "Limitation periods"
    assert "(1) Subject to section 11" in s["3"].text

    up = parse_upload(fixture_bytes("bc_12013_01.xml"), "limitation.xml", kind="act", code="SBC 2012, c 13")
    assert up.structured and up.detected == "bclaws_xml"


@pytest.mark.parametrize("data, name, message", [
    (b"<p>1 Hi</p>", "law.pdf", ".html, .htm or .xml"),
    (b"x" * (MAX_UPLOAD_BYTES + 1), "law.html", "larger than 20 MB"),
    (b"<p>1 Hi\x00</p>", "law.html", "binary"),
    (b"   ", "law.html", "empty"),
    (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>', "law.xml", "entities"),
    (b"<x><unclosed></x>", "law.xml", "not well-formed"),
])
def test_upload_rejects_unsafe_or_oversize_input(data, name, message):
    with pytest.raises(ParseError, match=message):
        parse_upload(data, name, kind="act", code="x")
