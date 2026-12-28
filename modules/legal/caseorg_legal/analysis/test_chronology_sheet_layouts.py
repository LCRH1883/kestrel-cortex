"""Events found in unusual Excel layouts: title rows, split dates, several date columns and merged cells."""

import io
import zipfile

import openpyxl

from caseorg_core.citations.services import verify_anchor
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_dates, timeline_discovery as discovery
from .services import timeline_sheets
from .test_evidence_matching import receipt_case  # noqa: F401
from .test_chronology_shared import _discover_all


def _save_workbook(wb: openpyxl.Workbook, xml_replacements: dict[str, list[tuple[str, str]]] | None = None) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    if not xml_replacements:
        return raw
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in xml_replacements:
                xml = data.decode("utf-8")
                for old, new in xml_replacements[item.filename]:
                    xml = xml.replace(old, new)
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out.getvalue()


def test_xlsx_deep_preamble_12_title_rows_and_paginated_headers(user, receipt_case, monkeypatch):
    monkeypatch.setattr(discovery, "BLOCK_LIMIT", 4)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Deep Preamble"
    for idx in range(1, 13):
        ws.append([f"Synthetic Cover Line {idx}"])
    ws.append(["Event Date", "Task", "Status"])
    ws.append(["2026-04-10", "Main Transformer Installed", "Completed"])
    ws.append(["2026-04-12", "Secondary Relay Tested", "Verified"])

    version = ingest(user, _save_workbook(wb), "deep-preamble.xlsx")
    _discover_all(user, receipt_case, process(version))
    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ).order_by("pk"))

    assert [(e.payload["date"]["date_start"], e.payload["date"]["precision"]) for e in events] == [
        ("2026-04-10", "day"),
        ("2026-04-12", "day"),
    ]
    assert "Task: Main Transformer Installed" in events[0].payload["description"]
    assert "Task: Secondary Relay Tested" in events[1].payload["description"]
    assert all(discovery.available(e, user) for e in events)


def test_xlsx_separate_year_month_day_columns_and_safety_guards(user, receipt_case):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "YMD Schedule"
    ws.append(["Year", "Month", "Day", "Event Description", "Formula Note"])
    ws.append(["2026", "4", "10", "Intake Valve Replaced", "=D2"])
    ws.append(["2026", "April", "15", "Pressure Gauge Calibrated", ""])
    ws.append(["2026", "05", "", "Monthly Safety Inspection", ""])
    # Negative rows: invalid Feb 30, formula Year, formula Month, formula Day.
    ws.append(["2026", "2", "30", "Impossible Calendar Event", ""])
    ws.append(["=2026", "4", "18", "Formula Year Event", ""])
    ws.append(["2026", "=4", "19", "Formula Month Event", ""])
    ws.append(["2026", "4", "=20", "Formula Day Event", ""])

    ko_ws = wb.create_sheet("Korean YMD")
    ko_ws.append(["연도", "월", "일", "내용"])
    ko_ws.append(["2026", "4", "12", "현장 배관 점검 완료"])

    hidden_ws = wb.create_sheet("Hidden Year Col")
    hidden_ws.append(["Year", "Month", "Day", "Event Description"])
    hidden_ws.append(["2026", "4", "22", "Hidden Year Column Event"])
    hidden_ws.column_dimensions["A"].hidden = True

    raw = _save_workbook(wb, {
        "xl/worksheets/sheet1.xml": [
            ("<f>2026</f></c>", "<f>2026</f><v>2026</v></c>"),
            ("<f>4</f></c>", "<f>4</f><v>4</v></c>"),
            ("<f>20</f></c>", "<f>20</f><v>20</v></c>"),
        ],
    })
    version = ingest(user, raw, "ymd-schedule.xlsx")
    run = process(version)
    _discover_all(user, receipt_case, run)

    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]

    by_date = {(e.payload["date"]["date_start"], e.payload["date"]["precision"]): e for e in events}
    assert set(by_date) == {
        ("2026-04-10", "day"),
        ("2026-04-15", "day"),
        ("2026-05-01", "month"),
        ("2026-04-12", "day"),
    }
    assert "Intake Valve Replaced" in by_date[("2026-04-10", "day")].payload["description"]
    assert "현장 배관 점검 완료" in by_date[("2026-04-12", "day")].payload["description"]

    # Anchor spans all date-part columns + description without touching formula col E.
    ev1 = by_date[("2026-04-10", "day")]
    quote = ev1.citations.get().anchor.quote
    assert "2026" in quote and "10" in quote and "Intake Valve Replaced" in quote

    all_text = " ".join(str(p.payload) for p in proposals)
    assert "Impossible Calendar Event" not in all_text
    assert "Formula Year Event" not in all_text
    assert "Formula Month Event" not in all_text
    assert "Formula Day Event" not in all_text
    assert "Hidden Year Column Event" not in all_text
    assert all(discovery.available(e, user) for e in events)

    # Marking a Day cell hidden in block attributes rejects both extraction and available().
    row2 = run.blocks.get(block_key="s1:r2")
    orig_geom = dict(row2.geometry)
    hidden_attrs = dict(orig_geom.get("attributes") or {})
    hidden_attrs["C"] = {**(hidden_attrs.get("C") or {}), "hidden": True}
    row2.geometry = {**orig_geom, "attributes": hidden_attrs}
    row2.save(update_fields=["geometry"])
    assert timeline_sheets.row_candidates(
        row2, {"A": "Year", "B": "Month", "C": "Day", "D": "Event Description"},
        dates_in=timeline_dates.dates_in, qualify=timeline_dates.qualify,
        non_occurrence=discovery.NON_OCCURRENCE, promise=discovery.PROMISE,
    ) == []
    assert not discovery.available(ev1, user)


def test_xlsx_split_date_and_time_columns_normalized_and_formula_safe(user, client, receipt_case):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Timed Log"
    ws.append(["Event Date", "Time", "Summary"])
    ws.append(["2026-04-10", "09:30", "Substation Breaker Tripped"])
    ws.append(["2026-04-11", "14:15:45", "Backup Generator Started"])
    ws.append(["2026-04-12", "2:05 PM", "Engineer Logged Clearance"])
    ws.append(["2026-04-13", "12:10 AM", "Midnight Shift Handover"])
    ws.append(["2026-04-14", "오후 3:40", "현장 복구 완료 확인"])
    ws.append(["April 2026", "08:00", "Month Precision Audit Entry"])
    ws.append(["2026-04-16", '="09:45"', "Formula Time Cell Entry"])

    raw = _save_workbook(wb, {
        "xl/worksheets/sheet1.xml": [
            ('<f>="09:45"</f></c>', '<f>="09:45"</f><v>09:45</v></c>'),
        ],
    })
    version = ingest(user, raw, "timed-log.xlsx")
    _discover_all(user, receipt_case, process(version))

    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ).order_by("pk"))
    by_date = {e.payload["date"]["date_start"]: e for e in events}

    assert by_date["2026-04-10"].payload["date"]["time"] == "09:30"
    assert by_date["2026-04-11"].payload["date"]["time"] == "14:15"
    assert by_date["2026-04-12"].payload["date"]["time"] == "14:05"
    assert by_date["2026-04-13"].payload["date"]["time"] == "00:10"
    assert by_date["2026-04-14"].payload["date"]["time"] == "15:40"
    # Time cell must not duplicate into the descriptive summary.
    assert "09:30" not in by_date["2026-04-10"].payload["description"]
    assert "2:05 PM" not in by_date["2026-04-12"].payload["description"]
    assert "오후 3:40" not in by_date["2026-04-14"].payload["description"]
    # Month-precision rows never attach clock time.
    assert by_date["2026-04-01"].payload["date"].get("time") is None
    # Formula Time cell between Date and Summary must be skipped (never crossed or attached).
    assert "2026-04-16" not in by_date

    # Accepting a timed row succeeds cleanly against Event DB constraints.
    timed = by_date["2026-04-10"]
    review = client.post(
        f"/api/proceedings/C1/analysis/suggestions/{timed.local_id}/review",
        {"revision": timed.revision, "action": "accept"},
        format="json",
    )
    assert review.status_code == 200, review.content


def test_spreadsheet_three_plus_date_columns_primary_selection_and_fail_closed(user, receipt_case):
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Clear Primary"
    ws1.append(["Created Date", "Event Date", "Updated Date", "Description"])
    ws1.append(["2026-04-01", "2026-04-10", "2026-04-12", "Coolant Leak Discovered"])

    ws2 = wb.create_sheet("Korean Primary")
    ws2.append(["생성일", "발생일", "수정일", "내용"])
    ws2.append(["2026-04-01", "2026-04-11", "2026-04-13", "배전반 차단기 교체 완료"])

    ws3 = wb.create_sheet("Ambiguous Two Primaries")
    ws3.append(["Filed Date", "Signed Date", "Updated Date", "Description"])
    ws3.append(["2026-04-05", "2026-04-06", "2026-04-07", "Ambiguous Dual Primary Row"])

    ws4 = wb.create_sheet("Metadata Only")
    ws4.append(["Created Date", "Logged Date", "Modified Date", "Description"])
    ws4.append(["2026-04-05", "2026-04-06", "2026-04-07", "Metadata Only Row"])

    version = ingest(user, _save_workbook(wb), "multi-date-cols.xlsx")
    _discover_all(user, receipt_case, process(version))

    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]

    assert [e.payload["date"]["date_start"] for e in events] == ["2026-04-10", "2026-04-11"]
    assert "Coolant Leak Discovered" in events[0].payload["description"]
    assert "배전반 차단기 교체 완료" in events[1].payload["description"]
    all_text = " ".join(str(p.payload) for p in proposals)
    assert "Ambiguous Dual Primary Row" not in all_text
    assert "Metadata Only Row" not in all_text


def test_two_column_vertical_kv_metadata_sheet_and_normal_table_distinction(user, receipt_case):
    wb = openpyxl.Workbook()
    kv = wb.active
    kv.title = "Case Metadata"
    kv.append(["Notice of Claim Filed", "2026-04-10"])
    kv.append(["Order Pronounced", "April 15th, 2026"])
    kv.append(["Case Docket Number", "CV-2026-0099"])

    titled_kv = wb.create_sheet("Titled Metadata")
    titled_kv.append(["Synthetic Filing Summary"])
    titled_kv.append(["Appeal Notice Served", "2026/04/18"])
    titled_kv.append(["Record Certified", "2026-04-20"])

    normal = wb.create_sheet("Normal Table")
    normal.append(["Date", "Event"])
    normal.append(["2026-04-25", "Standard Table Valve Audit"])

    version = ingest(user, _save_workbook(wb), "kv-and-table.xlsx")
    _discover_all(user, receipt_case, process(version))

    events = list(GraphSuggestion.objects.filter(
        proceeding=receipt_case, rule=discovery.RULE, kind=GraphSuggestion.Kind.EVENT,
    ).order_by("pk"))
    by_date = {e.payload["date"]["date_start"]: e for e in events}

    # Row 1 of both KV sheets must be preserved (never eaten as a table header).
    assert set(by_date) == {"2026-04-10", "2026-04-15", "2026-04-18", "2026-04-20", "2026-04-25"}
    assert "Notice of Claim Filed" in by_date["2026-04-10"].payload["description"]
    assert by_date["2026-04-10"].citations.get().anchor.segments[0]["block_key"] == "s1:r1"
    assert "Order Pronounced" in by_date["2026-04-15"].payload["description"]
    assert "Appeal Notice Served" in by_date["2026-04-18"].payload["description"]
    assert by_date["2026-04-18"].citations.get().anchor.segments[0]["block_key"] == "s2:r2"
    # Normal table retains its genuine header ("Event: Standard Table Valve Audit").
    assert "Event: Standard Table Valve Audit" in by_date["2026-04-25"].payload["description"]
    assert all(discovery.available(e, user) for e in events)


def test_xlsx_explicit_vertical_merged_date_cells_and_unmerged_blank_safety(user, receipt_case, monkeypatch):
    monkeypatch.setattr(discovery, "BLOCK_LIMIT", 2)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Merged Dates"
    ws.append(["Event Date", "Task", "Status"])
    ws.append(["2026-04-10", "Site Perimeter Secured", "Completed"])
    ws.append([None, "Drainage Line Flushed", "Completed"])
    ws.append([None, "Electrical Panel Inspected", "Completed"])
    ws.merge_cells("A2:A4")
    # Row 5: unmerged blank date cell -> MUST produce ZERO events (never fill down!).
    ws.append([None, "Unmerged Blank Date Task", "Completed"])

    # Sheet 2: vertically merged FORMULA date origin -> MUST produce ZERO events!
    ws2 = wb.create_sheet("Merged Formula")
    ws2.append(["Event Date", "Task"])
    ws2.append(["=DATE(2026,4,15)", "Merged Formula Origin Task"])
    ws2.append([None, "Merged Formula Covered Task"])
    ws2.merge_cells("A2:A3")

    raw = _save_workbook(wb, {
        "xl/worksheets/sheet2.xml": [
            ("<f>DATE(2026,4,15)</f></c>", "<f>DATE(2026,4,15)</f><v>2026-04-15</v></c>"),
        ],
    })
    version = ingest(user, raw, "merged-dates.xlsx")
    run = process(version)
    _discover_all(user, receipt_case, run)

    proposals = list(GraphSuggestion.objects.filter(proceeding=receipt_case, rule=discovery.RULE).order_by("pk"))
    events = [p for p in proposals if p.kind == GraphSuggestion.Kind.EVENT]

    assert len(events) == 3
    assert all(e.payload["date"]["date_start"] == "2026-04-10" for e in events)
    all_text = " ".join(str(p.payload) for p in proposals)
    assert "Unmerged Blank Date Task" not in all_text
    assert "Merged Formula Origin Task" not in all_text
    assert "Merged Formula Covered Task" not in all_text

    # Origin row has 1 citation; merged covered rows have 2 citations (describes + context -> origin cell).
    ev_r2, ev_r3, ev_r4 = events
    assert ev_r2.citations.count() == 1
    for covered, expected_key in ((ev_r3, "s1:r3"), (ev_r4, "s1:r4")):
        cits = list(covered.citations.order_by("order"))
        assert [(c.role, c.anchor.segments[0]["block_key"]) for c in cits] == [
            ("describes", expected_key),
            ("context", "s1:r2"),
        ]
        assert all(verify_anchor(c.anchor)["status"] == "resolved" for c in cits)
        assert discovery.available(covered, user)

    # Hiding the merged origin cell (s1:r2 col A) must cause available() to reject covered suggestions!
    origin_block = run.blocks.get(block_key="s1:r2")
    orig_geom = dict(origin_block.geometry)
    hidden_attrs = dict(orig_geom.get("attributes") or {})
    hidden_attrs["A"] = {**(hidden_attrs.get("A") or {}), "hidden": True}
    origin_block.geometry = {**orig_geom, "attributes": hidden_attrs}
    origin_block.save(update_fields=["geometry"])
    assert not discovery.available(ev_r3, user)
    assert not discovery.available(ev_r4, user)
