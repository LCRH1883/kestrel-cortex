"""Exercise the same multipart requests as the saved-page form, with no external service."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - fixture

from caseorg_legal.lawcite import services as citations

from . import ai_tools, services
from .models import Instrument, Section, SectionNote, SectionUse

ROUTE = "/api/legislation/provinces/upload"
FIRST = b"<p>1 Full records.</p><p>2 Delivery.</p><p>3 Ledger.</p>"
NEXT = b"<p>1 Revised records.</p><p>4 Filing.</p>"


def _post(world, page=FIRST, *, preview=False, name="page.html", **fields):
    return world["client"].post(ROUTE + ("/preview" if preview else ""), {
        "jurisdiction": "ab", "kind": "act", "title": "Records", "citation": "EX 01",
        "file": SimpleUploadedFile(name, page, content_type="text/html"), **fields,
    }, format="multipart")


def _review(world, page=FIRST, **fields):
    response = _post(world, page, preview=True, **fields)
    assert response.status_code == 200, response.content
    return response.json()


def _note(world, label):
    return SectionNote.objects.create(
        section=Section.objects.get(label=label), body="Synthetic private text", created_by=world["user"],
        proceeding=world["C1"],
    )


def test_preview_then_confirm_with_pins_and_notes(world, provinces):  # noqa: F811
    first = _review(world)
    assert first["section_count"] == 3 and first["stats"] == {"created": 3, "updated": 0, "deleted": 0, "kept": 0}
    assert not first["structured"] and first["samples"][0]["excerpt"] == "Full records."
    assert first["existing_id"] is None and not Instrument.objects.exists()
    assert _post(world, preview_key=first["preview_key"]).status_code == 201
    inst = Instrument.objects.get()
    section = inst.sections.get(label="1")
    pin = SectionUse.objects.create(
        section=section, proceeding=world["C1"], claim=ClaimIssue.objects.filter(proceeding=world["C1"]).first(),
        role="supporting", proposition="Synthetic claim", created_by=world["user"],
        snapshot_sha=section.text_sha, text_snapshot=section.text,
    )
    note = _note(world, "2")
    _note(world, "1")  # a section is counted once even if both pinned and noted
    preview = _review(world, NEXT)
    assert preview["existing_id"] == inst.id and preview["previous_title"] == "Records"
    assert preview["stats"] == {"created": 1, "updated": 1, "deleted": 1, "kept": 1}
    assert preview["protected_updates"] == 1 and preview["missing_labels"] == ["2", "3"]
    assert preview["changed_labels"] == ["1"]
    assert "Synthetic" not in str(preview) and "C1" not in str(preview)
    assert _post(world, NEXT).status_code == 409
    assert inst.sections.count() == 3 and inst.sections.get(label="1").text == "Full records."
    assert not inst.sections.get(label="2").repealed
    response = _post(world, NEXT, preview_key=preview["preview_key"])
    assert response.status_code == 200 and response.json()["stats"] == preview["stats"]
    assert response.json()["id"] == inst.id and inst.sections.get(label="1").pk == section.pk
    assert not inst.sections.filter(label="3").exists()
    pin.refresh_from_db()
    note.refresh_from_db()
    assert pin.changed_since_pinned and pin.text_snapshot == "Full records."
    assert note.section.missing_from_source and note.section.text == "Delivery."
    assert not note.section.explicitly_repealed
    assert citations.section_warnings(world["C1"], [note.section]) == [citations.W_MISSING]
    toc = next(r for r in services.instrument_detail(inst)["toc"] if r["label"] == "2")
    detail = services.section_detail(note.section)
    result = services.search_sections("Delivery")["results"][0]
    tool = ai_tools.read({"instrument_code": inst.code, "jurisdiction": "ab", "label": "2"},
                         user=world["user"], proceeding=world["C1"], run={})
    for row in (toc, detail, result, tool):
        assert row["missing_from_source"] and not row["repealed"]
    assert tool["consolidated_to"] is None
    restore = _review(world)
    assert _post(world, preview_key=restore["preview_key"]).status_code == 200
    note.refresh_from_db()
    assert note.section.id == toc["id"] and not note.section.missing_from_source
    assert citations.section_warnings(world["C1"], [note.section]) == []
    assert provinces.urls == []


@pytest.mark.parametrize("change", [
    {"title": "Another title"}, {"citation": "Other"}, {"kind": "regulation"}, {"jurisdiction": "on"},
    {"official_url": "https://example.invalid/"}, {"name": "different.html"}, {"page": NEXT},
])
def test_changed_input_cannot_use_a_preview(world, change):  # noqa: F811
    key = _review(world)["preview_key"]
    response = _post(world, **change, preview_key=key)
    assert response.status_code == 409 and response.json()["code"] == "stale_preview"
    assert not Instrument.objects.exists()


def test_intervening_import_or_note_invalidates_confirmation(world):  # noqa: F811
    key = _review(world)["preview_key"]
    assert _post(world).status_code == 201
    assert _post(world, preview_key=key).status_code == 409
    key = _review(world, NEXT)["preview_key"]
    _note(world, "2")
    assert _post(world, NEXT, preview_key=key).status_code == 409
    assert Section.objects.count() == 3
    key = _review(world, NEXT)["preview_key"]
    assert _post(world, FIRST.replace(b"Full", b"Current")).status_code == 200
    assert _post(world, NEXT, preview_key=key).status_code == 409
    assert Section.objects.get(label="1").text == "Current records."


def test_conflicting_citation_and_empty_file_are_never_saved(world):  # noqa: F811
    prefix = "a" * 80
    assert _post(world, citation=prefix + " One").status_code == 201
    for preview in (False, True):
        assert _post(world, NEXT, preview=preview, citation=prefix + " Two").status_code == 409
        assert _post(world, b"<p hidden>1 Old.</p>", preview=preview, citation=prefix + " One").status_code == 400
    assert Section.objects.count() == 3


def test_bc_xml_has_to_match_the_selected_province_and_type(world):  # noqa: F811
    page = b"""<act xmlns="urn:gov.bc.ca:examples"><content>
        <section><num>1</num><text>Public records.</text></section></content></act>"""
    wrong = _post(world, page, preview=True, name="records.xml", jurisdiction="on")
    assert wrong.status_code == 400 and wrong.json()["code"] == "wrong_jurisdiction"
    mismatch = _post(world, page, name="records.xml", jurisdiction="bc", kind="regulation")
    assert mismatch.status_code == 400 and not Instrument.objects.exists()
    result = _review(world, page, name="records.xml", jurisdiction="bc")
    assert result["structured"] and result["detected"] == "bclaws_xml"
    assert not Instrument.objects.exists()
