"""Events found in Excel logs: headers over several rows, pages and citations."""

import io
import zipfile

import openpyxl

from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review.models import Restriction

from .models import GraphSuggestion
from .services import timeline_discovery as discovery
from .services import timeline_sheets
from .test_evidence_matching import receipt_case  # noqa: F401
from .test_chronology_shared import _discover_all


def _build_xlsx_milestone_log() -> bytes:
    """Synthetic multi-row header schedule/incident XLSX with formulas, hidden column, hidden row, and hidden sheet."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Incident Log"
    ws["A1"] = "Synthetic Project Milestone Log"
    ws["A2"], ws["B2"], ws["C2"], ws["D2"], ws["E2"] = "Schedule", "Milestone", "Milestone", "Derived", "Internal"
    ws["A3"], ws["B3"], ws["C3"], ws["D3"], ws["E3"] = "Event Date", "Task", "Status", "Formula Note", "Hidden Notes"
    # Row 4: valid occurrence with formula in col D and hidden col E.
    ws.append(["2026-04-10", "Permit Application", "Approved", "=B4", "SECRET_HIDDEN_COLUMN_TEXT"])
    # Row 5: planned/tentative row -> must become PROPOSITION, never confirmed EVENT.
    ws.append(["2026-04-18", "Roof Repair Inspection", "Planned tentative check", "=B5", "SECRET_PLANNED_NOTE"])
    # Row 6: denied row -> must become PROPOSITION.
    ws.append(["2026-04-19", "Boiler Overhaul Claim", "Denied by reviewer", "=B6", "SECRET_DENIED_NOTE"])
    # Row 7: formula date -> must be skipped (never use formula as date).
    ws.append(["=DATE(2026,4,20)", "Formula Date Milestone", "Approved", "", ""])
    # Row 8: formula description -> must be skipped (never use formula as description).
    ws.append(["2026-04-22", '="Computed Formula Description"', "", "", ""])
    # Row 9: hidden row -> must never be extracted or exposed.
    ws.append(["2026-04-25", "Hidden Row Incident Report", "Approved", "", ""])
    ws.row_dimensions[9].hidden = True
    ws.column_dimensions["E"].hidden = True

    hidden_ws = wb.create_sheet("Hidden Sheet")
    hidden_ws.sheet_state = "hidden"
    hidden_ws.append(["Event Date", "Task", "Status"])
    hidden_ws.append(["2026-04-26", "Hidden Sheet Incident Report", "Approved"])

    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()

    # Inject cached formula values into sheet1 XML to simulate Excel-saved cached formula cells.
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = data.decode("utf-8")
                xml = xml.replace("<f>B4</f></c>", '<f>B4</f><v>Permit Application</v></c>')
                xml = xml.replace("<f>DATE(2026,4,20)</f></c>", '<f>DATE(2026,4,20)</f><v>2026-04-20</v></c>')
                xml = xml.replace(
                    '<f>="Computed Formula Description"</f></c>',
                    '<f>="Computed Formula Description"</f><v>Computed Formula Description</v></c>',
                )
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out.getvalue()


def test_xlsx_multi_row_header_chronology_and_guards(user, receipt_case):
    version = ingest(user, _build_xlsx_milestone_log(), "milestone-log.xlsx")
    run = process(version)
    assert version.kind == DocumentVersion.Kind.XLSX

    _discover_all(user, receipt_case, run)
    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))

    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]
    propositions = [p for p in proposals if p.kind == GraphSuggestion.Kind.PROPOSITION]

    # Only Row 4 (2026-04-10, Permit Application, Approved) should become a confirmed EVENT.
    assert len(events) == 1
    ev = events[0]
    assert ev.payload["date"]["date_start"] == "2026-04-10"
    desc = ev.payload["description"]
    assert "Permit Application" in desc
    assert "Milestone > Task" in desc
    assert "Approved" in desc
    # Formula cells, hidden columns, hidden rows, and hidden sheets must never leak.
    all_text = " ".join(str(p.payload) for p in proposals)
    assert "SECRET_HIDDEN_COLUMN_TEXT" not in all_text
    assert "SECRET_PLANNED_NOTE" not in all_text
    assert "Formula Date Milestone" not in all_text
    assert "Computed Formula Description" not in all_text
    assert "Hidden Row Incident Report" not in all_text
    assert "Hidden Sheet Incident Report" not in all_text

    # Rows 5 & 6 (planned / denied) become PROPOSITION, never confirmed EVENT.
    assert len(propositions) == 2
    prop_texts = " ".join(p.payload["text"] for p in propositions)
    assert "Roof Repair Inspection" in prop_texts
    assert "Boiler Overhaul Claim" in prop_texts

    # Verify exact sheet_row anchor, verify_anchor(), and available().
    anchor = ev.citations.get().anchor
    seg = anchor.segments[0]
    assert seg["block_key"] == "s1:r4"
    assert verify_anchor(anchor)["status"] == "resolved"
    assert discovery.available(ev, user)
    row4_block = run.blocks.get(block_key="s1:r4")
    assert timeline_sheets.anchor_permitted(row4_block, seg["start"], seg["end"])

    # An anchor intersecting a formula cell (col D in row 4) must be rejected by anchor_permitted().
    formula_span = row4_block.geometry["cells"][3]
    assert not timeline_sheets.anchor_permitted(row4_block, formula_span[0], formula_span[1])

    # Marking a cited cell hidden in block geometry causes available() to reject it.
    orig_geometry = dict(row4_block.geometry)
    hidden_attrs = dict(orig_geometry.get("attributes") or {})
    hidden_attrs["A"] = {**(hidden_attrs.get("A") or {}), "hidden": True}
    row4_block.geometry = {**orig_geometry, "attributes": hidden_attrs}
    row4_block.save(update_fields=["geometry"])
    assert not discovery.available(ev, user)
    row4_block.geometry = orig_geometry
    row4_block.save(update_fields=["geometry"])
    assert discovery.available(ev, user)

    # Sealing the evidence item via Restriction hides the suggestion in available().
    sealed = Restriction.objects.create(
        item=version.evidence_item,
        category=Restriction.Category.SEALED,
        audience=Restriction.Audience.ALL,
        basis="sealed",
        created_by=user,
    )
    assert not discovery.available(ev, user)
    sealed.delete()
    assert discovery.available(ev, user)

    # Superseding the run hides the suggestion in available().
    newer = ExtractionRun.objects.create(
        version=version, generation=run.generation + 1, status=ExtractionRun.Status.READY,
        profile=run.profile,
    )
    assert not discovery.available(ev, user)
    newer.delete()
    assert discovery.available(ev, user)

    # Revoking the UseGrant hides the suggestion in available().
    UseGrant.objects.filter(proceeding=receipt_case, acquisition__blob=version.blob).update(status="revoked")
    assert not discovery.available(ev, user)


def test_sheet_candidate_only_uses_cells_reachable_by_its_citation(user, client, receipt_case):
    version = ingest(user, (
        "Event Date,Event Summary,Calculation,Note\n"
        "2026-04-02,Cooling Pump Shut Down,=1,Uncited identifier\n"
        "2026-04-03,OK,=1,Description after formula\n"
        "2026-04-04,Annual Inspection,=1,Cancelled\n"
    ).encode(), "citation-boundaries.csv")
    _discover_all(user, receipt_case, process(version))
    event = GraphSuggestion.objects.get(proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT)
    assert "Uncited identifier" not in event.payload["description"]
    assert event.citations.get().anchor.quote == "2026-04-02\tCooling Pump Shut Down"

    base = "/api/proceedings/C1/analysis"
    pending = client.get("/api/proceedings/C1/intelligence/facts/chronology")
    assert pending.status_code == 200
    assert [row["id"] for row in pending.json()["results"]] == [event.local_id]
    review = client.post(f"{base}/suggestions/{event.local_id}/review", {
        "revision": event.revision, "action": "accept",
    }, format="json")
    assert review.status_code == 200, review.content
    timeline = client.get(f"{base}/timeline?dimension=reported")
    assert timeline.status_code == 200
    assert "Cooling Pump Shut Down" in str(timeline.json())


def test_xlsx_paginated_discovery_preserves_multi_row_headers(user, receipt_case, monkeypatch):
    monkeypatch.setattr(discovery, "BLOCK_LIMIT", 2)
    version = ingest(user, _build_xlsx_milestone_log(), "paginated-milestones.xlsx")
    run = process(version)

    _discover_all(user, receipt_case, run)
    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ))
    assert len(events) == 1
    assert events[0].payload["date"]["date_start"] == "2026-04-10"
    assert "Milestone > Task: Permit Application" in events[0].payload["description"]
    assert discovery.available(events[0], user)
