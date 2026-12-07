"""Parser on trimmed Justice Canada XML: labels, order, nesting, marginal notes, repealed, schedules."""

import pytest

from .conftest import fixture_bytes
from .parser import ParseError, parse_instrument


def _parse(name: str, kind: str = "act"):
    return parse_instrument(fixture_bytes(name), kind=kind, code=name[:-4])


def test_act_identification_and_section_order():
    inst = _parse("A-1.3.xml")
    assert inst.short_title == "Addition of Lands to Reserves and Reserve Creation Act"
    assert inst.long_title.startswith("An Act to facilitate the setting apart of lands")
    assert inst.citation == "S.C. 2018, c. 27, s. 675"
    assert str(inst.in_force_start) == "2025-07-25"
    assert not inst.repealed
    labels = [s.label for s in inst.sections]
    assert labels[:4] == ["1", "2", "3", "4"]
    assert [s.order for s in inst.sections] == list(range(1, len(labels) + 1))
    assert inst.sections[0].anchor == "s-1"


def test_marginal_notes_paths_and_definitions():
    by = {s.label: s for s in _parse("A-1.3.xml").sections}
    assert by["1"].heading == "Short title" and by["1"].path == "Short Title"
    assert by["2"].heading == "Definitions" and by["2"].path == "Interpretation"
    text = by["2"].text
    assert text.startswith("The following definitions apply in this Act.")
    assert "\n  “band” has the same meaning as in subsection 2(1) of the Indian Act. (bande)" in text
    assert by["4"].heading == "Setting lands apart" and by["4"].path == "Setting Apart of Lands"


def test_subsections_paragraphs_keep_labels_and_nesting():
    s4 = {s.label: s for s in _parse("A-1.3.xml").sections}["4"]
    lines = s4.text.split("\n")
    assert lines[0].startswith("(1) The Minister may, by order")
    assert lines[1].startswith("(2) Lands set apart as a reserve")
    assert lines[2].startswith("  (a) an agreement between the First Nation")
    assert lines[4] == ("  (c) the interest or right is granted to the person or entity"
                        " in accordance with section 5 or 6.")
    assert lines[5].startswith("(3) As of the time")
    # Subsection marginal notes and historical notes are not part of the text.
    assert "Interests or rights" not in s4.text and "2018, c. 27" not in s4.text


def test_subparagraphs_clauses_and_part_path():
    inst = _parse("C-46.xml")
    assert inst.short_title == "Criminal Code" and inst.citation == "R.S.C. 1985, c. C-46"
    s = {x.label: x for x in inst.sections}["423.3"]
    assert s.heading == "Intimidation — building used for religious worship, etc."
    assert "\n    (i) for religious worship, or" in s.text
    assert "\n      (A) for administrative, social, cultural or sports activities or events," in s.text
    assert "\n  (b) a cemetery." in s.text
    assert s.path.startswith("Part I")


def test_repealed_section_and_repealed_form():
    by = {s.label: s for s in _parse("A-1.3.xml").sections}
    assert by["3"].repealed and by["3"].text == "[Repealed, 2019, c. 29, s. 377]"
    assert not by["4"].repealed
    form = {s.label: s for s in _parse("C-46.xml").sections}["Form 28.1"]
    assert form.repealed and form.anchor == "sch-Form-28.1"


def test_schedules_lists_and_tables():
    by = {s.label: s for s in _parse("A-1.xml").sections}
    assert list(by) == ["1", "Schedule I", "Schedule II"]
    one = by["Schedule I"]
    assert one.heading == "Government Institutions"
    assert one.text.split("\n")[:3] == ["(Section 3)", "Departments and Ministries of State",
                                        "Department for Women and Gender Equality"]
    assert "Ministère" not in one.text  # English only
    assert "Aeronautics Act | subsection 4.79(1)" in by["Schedule II"].text
    assert "1980-81-82-83" not in by["1"].text  # historical note left out


def test_regulation_and_whole_act_repealed():
    reg = _parse("C.R.C.,_c._1015.xml", kind="regulation")
    assert reg.citation == "C.R.C., c. 1015"
    assert reg.short_title == "Fair Wages and Hours of Labour Regulations"
    assert reg.repealed and all(s.repealed for s in reg.sections)
    act = _parse("F-12.xml")
    assert act.repealed and act.sections == [] and act.short_title == "Fish Inspection Act"


def test_duplicate_labels_get_a_suffix():
    xml = (b"<Statute><Identification><ShortTitle>T</ShortTitle></Identification>"
           b"<Schedule><Repealed>[Repealed]</Repealed></Schedule><Schedule><Text>x</Text></Schedule></Statute>")
    inst = parse_instrument(xml, kind="act", code="T-1")
    assert [s.label for s in inst.sections] == ["Schedule", "Schedule (2)"]


def test_entities_are_not_resolved_and_bad_xml_is_refused():
    xxe = (b'<?xml version="1.0"?><!DOCTYPE Statute [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
           b"<Statute><Identification><ShortTitle>T</ShortTitle></Identification>"
           b"<Body><Section><Label>1</Label><Text>a &x; b</Text></Section></Body></Statute>")
    inst = parse_instrument(xxe, kind="act", code="T-1")
    assert "root:" not in inst.sections[0].text
    with pytest.raises(ParseError):
        parse_instrument(b"<Statute><unclosed></Statute>", kind="act", code="T-1")
    with pytest.raises(ParseError):
        parse_instrument(b"<Other/>", kind="act", code="T-1")
