"""Tests for broadened spreadsheet interpretation, cross-column context, formula provenance, and header-aware matching."""

import csv
import io
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import spreadsheet_label
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import FactualProposition
from .services import (
    evidence_matching,
    fact_grounding,
    fact_model,
    fact_sources,
    link_ranked_matching,
    link_semantic_matching,
    sheet_interpretation,
)
from .test_evidence_matching import create_receipt_case


def _xlsx_bytes(build) -> bytes:
    workbook = Workbook()
    build(workbook)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def _csv_bytes(rows) -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


def _synthetic_block(sheet: int, row: int, values: list[str], *, title="Sheet1", attributes=None, pk=None):
    spans, offset = [], 0
    for val in values:
        spans.append([offset, offset + len(val)])
        offset += len(val) + 1
    return SimpleNamespace(
        pk=pk or row,
        block_type="sheet_row",
        block_key=f"s{sheet}:r{row}",
        heading_path=[title, f"Row {row}"],
        text="\t".join(values),
        geometry={"sheet": sheet, "row": row, "cells": spans, "attributes": attributes or {}},
    )


def test_multirow_and_merged_headers_en_and_ko_xlsx_and_csv(user):
    def build_en_ko(wb):
        ws = wb.active
        ws.title = "Payments"
        ws["A1"] = "Item"
        ws["B1"] = "Q1 2026"
        ws.merge_cells("A1:A2")
        ws.merge_cells("B1:D1")
        ws["B2"], ws["C2"], ws["D2"] = "Date", "Payee", "Amount"
        ws.append(["INV-1", "2026-01-15", "Alpha Supply", "400.00"])
        ws.append(["INV-2", "2026-02-20", "Beta Roofing", "650.00"])

        ko = wb.create_sheet("지급대장")
        ko["A1"] = "번호"
        ko["B1"] = "지급 내역"
        ko["D1"] = "승인 정보"
        ko.merge_cells("A1:A2")
        ko.merge_cells("B1:C1")
        ko.merge_cells("D1:E1")
        ko["B2"], ko["C2"], ko["D2"], ko["E2"] = "일자", "금액", "담당자", "상태"
        ko.append(["1", "2026-04-01", "1,500,000", "김민지", "승인"])

    version = ingest(user, _xlsx_bytes(build_en_ko), "multirow_headers.xlsx")
    run = process(version)
    assert run.status == "ready"
    regions = sheet_interpretation.interpret_sheet(run.blocks.order_by("order"))
    assert len(regions) == 2

    en_region, ko_region = regions
    assert en_region["sheet_title"] == "Payments"
    assert en_region["header_rows"] == [1, 2]
    assert en_region["column_headers"] == {
        "A": "Item",
        "B": "Q1 2026 > Date",
        "C": "Q1 2026 > Payee",
        "D": "Q1 2026 > Amount",
    }
    assert len(en_region["data_rows"]) == 2
    first_cells = {c["col"]: c for c in en_region["data_rows"][0]["cells"]}
    assert first_cells["C"]["header"] == "Q1 2026 > Payee"
    assert first_cells["C"]["value"] == "Alpha Supply"

    assert ko_region["sheet_title"] == "지급대장"
    assert ko_region["header_rows"] == [1, 2]
    assert ko_region["column_headers"] == {
        "A": "번호",
        "B": "지급 내역 > 일자",
        "C": "지급 내역 > 금액",
        "D": "승인 정보 > 담당자",
        "E": "승인 정보 > 상태",
    }
    ko_cells = {c["col"]: c for c in ko_region["data_rows"][0]["cells"]}
    assert ko_cells["D"]["header"] == "승인 정보 > 담당자"
    assert ko_cells["E"]["value"] == "승인"

    # CSV multi-row group headers (no merge metadata) + ragged data row fallback.
    csv_version = ingest(user, _csv_bytes([
        ["", "Payments", "", "", "Approval", ""],
        ["ID", "Date", "Payee", "Amount", "Owner", "Status"],
        ["1", "2026-01-15", "Alpha Co", "400.00", "Dana", "Approved", "Extra Note"],
        ["2", "2026-01-20", "Beta Co"],
    ]), "multirow.csv")
    csv_run = process(csv_version)
    assert csv_run.status == "ready"
    csv_region, = sheet_interpretation.interpret_sheet(csv_run.blocks.order_by("order"))
    assert csv_region["header_rows"] == [1, 2]
    assert csv_region["column_headers"] == {
        "A": "ID",
        "B": "Payments > Date",
        "C": "Payments > Payee",
        "D": "Payments > Amount",
        "E": "Approval > Owner",
        "F": "Approval > Status",
    }
    assert csv_region["data_rows"][0]["cells"][6]["header"] == ""
    assert csv_region["data_rows"][0]["cells"][6]["value"] == "Extra Note"
    assert len(csv_region["data_rows"][1]["cells"]) == 3


def test_merge_origin_metadata_and_headerless_fallback():
    # Support merge_origin metadata in attributes and headerless data-only sheets.
    blocks = [
        _synthetic_block(
            1, 1, ["", "Payments", "", ""],
            attributes={"B": {"type": "s"}, "C": {"merge_origin": "B1"}, "D": {"merge_origin": "B1"}},
        ),
        _synthetic_block(1, 2, ["ID", "Date", "Payee", "Amount"]),
        _synthetic_block(1, 3, ["1", "2026-04-01", "North Shore", "500.00"]),
    ]
    region, = sheet_interpretation.interpret_sheet(blocks)
    assert region["header_rows"] == [1, 2]
    assert region["column_headers"] == {
        "A": "ID",
        "B": "Payments > Date",
        "C": "Payments > Payee",
        "D": "Payments > Amount",
    }

    headerless = [
        _synthetic_block(1, 1, ["2026-04-01", "1500.00", "R-1709"]),
        _synthetic_block(1, 2, ["2026-04-02", "820.50", "R-1710"]),
    ]
    plain, = sheet_interpretation.interpret_sheet(headerless)
    assert plain["header_rows"] == []
    assert plain["column_headers"] == {}
    assert len(plain["data_rows"]) == 2


def test_formula_provenance_fail_closed_no_evaluation(user):
    # Synthetic attributes covering unverified cached, error (#REF! and #DIV/0!), and missing cache states.
    block = _synthetic_block(
        1, 2,
        ["Permit Fee", "=SUM(B2:B4)", "=A2/0", "=BAD!A1", "=B2*2", "SECRET"],
        attributes={
            "A": {"type": "s"},
            "B": {"type": "f", "cached": "1500.00", "cache_state": "unverified"},
            "C": {"type": "f", "cached": "#DIV/0!", "cache_state": "error"},
            "D": {"type": "f", "cached": "#REF!", "cache_state": "error"},
            "E": {"type": "f", "cached": "", "cache_state": "missing"},
            "F": {"type": "s", "hidden": True},
        },
    )
    interpreted = sheet_interpretation.interpret_sheet_block(
        block, {"A": "Item", "B": "Total", "C": "Ratio", "D": "Ref", "E": "Doubled", "F": "Private"},
    )
    by_col = {c["col"]: c for c in interpreted["cells"]}
    assert "F" not in by_col  # hidden cell excluded

    assert by_col["A"]["kind"] == "literal" and by_col["A"]["verified"] is True
    assert by_col["B"]["kind"] == "formula" and by_col["B"]["verified"] is False
    assert (by_col["B"]["formula"], by_col["B"]["cached"], by_col["B"]["cache_state"]) == (
        "=SUM(B2:B4)", "1500.00", "unverified",
    )
    assert (by_col["B"]["cached_value"], by_col["B"]["formula_state"]) == ("1500.00", "unverified")

    assert (by_col["C"]["cache_state"], by_col["C"]["cached"]) == ("error", "#DIV/0!")
    assert (by_col["D"]["cache_state"], by_col["D"]["cached"]) == ("error", "#REF!")
    assert (by_col["E"]["cache_state"], by_col["E"]["cached"]) == ("missing", None)
    assert len(interpreted["formulas"]) == 4

    # Row context must never include hidden cells or unverified cached formula results.
    summary = sheet_interpretation.format_row_context(interpreted)
    assert summary == "Row 2 [Item: Permit Fee]"
    assert "1500.00" not in summary and "SECRET" not in summary and "#DIV/0!" not in summary

    # Real openpyxl workbook without cached values confirms missing formula state and zero evaluation.
    def build_uncached(wb):
        ws = wb.active
        ws.append(["Item", "Amount", "Formula"])
        ws.append(["Deposit", 100, "=B2*3"])

    version = ingest(user, _xlsx_bytes(build_uncached), "uncached_formula.xlsx")
    run = process(version)
    region, = sheet_interpretation.interpret_sheet(run.blocks.order_by("order"))
    data_cells = {c["col"]: c for c in region["data_rows"][0]["cells"]}
    assert data_cells["C"]["kind"] == "formula"
    assert data_cells["C"]["formula"] == "=B2*3"
    assert data_cells["C"]["cache_state"] == "missing"
    assert data_cells["C"]["cached"] is None
    assert data_cells["C"]["verified"] is False


def test_read_window_populates_header_and_sibling_context_preserving_strict_offsets(user):
    proceeding = Proceeding.objects.get(code="C1")
    note_text = "On 14 March I promised to pay by 30 April."

    def build_schedule(wb):
        ws = wb.active
        ws.title = "Schedule"
        ws["A1"] = "Task"
        ws["B1"] = "Approval"
        ws.merge_cells("A1:A2")
        ws.merge_cells("B1:D1")
        ws["B2"], ws["C2"], ws["D2"], ws["E2"], ws["F2"] = "Owner", "Status", "Date", "Notes", "Calc"
        ws["G2"] = "Private"
        ws.append(["Permit Application", "Dana", "Approved", "2026-04-10", note_text, "=1+1", "HIDDEN_VAL"])
        ws.column_dimensions["G"].hidden = True

    version = ingest(user, _xlsx_bytes(build_schedule), "schedule_context.xlsx")
    run = process(version)
    assert run.status == "ready"
    blocks = list(run.blocks.order_by("order"))
    header_block = blocks[0]
    data_block = blocks[2]  # Row 3

    # Reading a header row leaves context empty.
    header_source = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=header_block.pk)
    assert header_source.context == ()

    # Walk to cell C3 ("Approved") and E3 (note_text) on the data row.
    s_a = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=data_block.pk)
    s_b = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=data_block.pk, start=s_a.next_start)
    s_c = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=data_block.pk, start=s_b.next_start)
    s_d = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=data_block.pk, start=s_c.next_start)
    s_e = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=data_block.pk, start=s_d.next_start)

    assert s_c.window.text == "Approved"
    assert s_c.window.start == data_block.geometry["cells"][2][0]
    assert s_c.context == (
        ("Task", "Permit Application"),
        ("Approval > Owner", "Dana"),
        ("Approval > Date", "2026-04-10"),
        ("Notes", note_text),
        ("Approval > Status", None),
    )
    # Formula cell F3 and hidden cell G3 are never exposed in windows or context.
    assert s_e.window.text == note_text
    assert s_e.next_start is None
    assert all("HIDDEN_VAL" not in str(item) and "=1+1" not in str(item) for item in s_c.context)

    # Strict validation: exact single-cell quote passes, cross-cell and off-by-one fail.
    valid_reply = fact_model._groundable(note_text, {"extractions": [{
        "promise": note_text, "promise_attributes": {"stance": "reported", "action": "promised to pay"},
    }]}, exact=True)
    claims = fact_sources.validate_reply(user, proceeding, s_e, valid_reply)
    assert len(claims) == 1
    assert claims[0].evidence.start == data_block.geometry["cells"][4][0]
    assert claims[0].evidence.text == note_text

    # Cross-cell quote (valid for s_e, submitted against s_c) MUST be rejected.
    with pytest.raises(fact_grounding.GroundingError):
        fact_sources.validate_reply(user, proceeding, s_c, valid_reply)

    # Fuzzy / off-by-one offset MUST be rejected.
    valid_reply["claims"][0]["fields"]["action"]["start"] += 1
    with pytest.raises(fact_grounding.GroundingError, match="does not match"):
        fact_sources.validate_reply(user, proceeding, s_e, valid_reply)

    # Cross-column row summary helper matches expected compact format.
    regions = sheet_interpretation.interpret_sheet(blocks)
    summary = sheet_interpretation.format_row_context(regions[0]["data_rows"][0])
    assert summary.startswith("Row 3 [Task: Permit Application | Approval > Owner: Dana | Approval > Status: Approved | Approval > Date: 2026-04-10")
    assert "HIDDEN_VAL" not in summary


def test_non_statement_multisheet_sparse_titles_and_separator_rows(user):
    def build_multisheet(wb):
        sched = wb.active
        sched.title = "Project Schedule"
        sched.append(["Project Schedule — Spring 2026"])
        sched.append([])  # empty separator row
        sched.append(["Task", "Owner", "Status", "Date"])
        sched.append(["Permit Application", "Dana", "Approved", "2026-04-10"])
        sched.append(["Site Inspection", "Minji", "Pending", "2026-04-18"])

        log = wb.create_sheet("Incident Log")
        log.append(["Incident Register"])
        log.append(["Incident", "Reported Date", "Severity", "Disposition"])
        log.append(["Water ingress in lobby", "2026-03-02", "High", "Escalated"])
        log.append([])  # empty separator row between two tables on same sheet
        log.append(["Reviewer", "Decision", "Review Date"])
        log.append(["Sam", "Cleared", "2026-03-05"])

    version = ingest(user, _xlsx_bytes(build_multisheet), "non_statement_workbook.xlsx")
    run = process(version)
    assert run.status == "ready"
    regions = sheet_interpretation.interpret_sheet(run.blocks.order_by("order"))
    assert len(regions) == 3

    r_sched, r_inc, r_rev = regions
    assert r_sched["sheet_title"] == "Project Schedule"
    assert r_sched["table_title"] == "Project Schedule — Spring 2026"
    assert r_sched["header_rows"] == [3]
    assert r_sched["column_headers"] == {"A": "Task", "B": "Owner", "C": "Status", "D": "Date"}
    assert [row["row_number"] for row in r_sched["data_rows"]] == [4, 5]
    assert sheet_interpretation.format_row_context(r_sched["data_rows"][0]) == (
        "Row 4 [Task: Permit Application | Owner: Dana | Status: Approved | Date: 2026-04-10]"
    )

    assert r_inc["sheet_title"] == "Incident Log"
    assert r_inc["table_title"] == "Incident Register"
    assert r_inc["header_rows"] == [2]
    assert r_inc["column_headers"] == {
        "A": "Incident", "B": "Reported Date", "C": "Severity", "D": "Disposition",
    }
    assert [row["row_number"] for row in r_inc["data_rows"]] == [3]

    assert r_rev["sheet_title"] == "Incident Log"
    assert r_rev["header_rows"] == [5]
    assert r_rev["column_headers"] == {"A": "Reviewer", "B": "Decision", "C": "Review Date"}
    assert [row["row_number"] for row in r_rev["data_rows"]] == [6]


def test_header_aware_ranked_matching_general_and_identifier_without_leaking_hidden(user, monkeypatch):
    monkeypatch.setattr(link_semantic_matching, "candidates", lambda *args: [])
    case = create_receipt_case(user)

    def build_matrix(wb):
        ws = wb.active
        ws.title = "Transfers"
        ws["A1"] = "Item"
        ws["B1"] = "Transfer"
        ws.merge_cells("A1:A2")
        ws.merge_cells("B1:C1")
        ws["B2"], ws["C2"], ws["D2"] = "Status", "Detail", "Private"
        ws.append(["Permit Application", "Completed", "Signed by clerk", "HIDDEN_R-9999"])
        ws.append(["Wire Batch", "Received R-1709", "Morning settlement", "SECRET_NOTE"])
        ws.append(["Wire Batch", "Pending R-1710", "Afternoon queue", "SECRET_OTHER"])
        ws.column_dimensions["D"].hidden = True

    version = ingest(user, _xlsx_bytes(build_matrix), "transfer_matrix.xlsx")
    run = process(version)
    assert run.status == "ready"

    # 1. General-language query split between multi-row header ("Transfer > Status") and data cell ("Permit Application", "Completed").
    fact = FactualProposition.objects.get(proceeding=case, local_id="P1709")
    fact.text = "The permit application transfer status was completed."
    fact.save(update_fields=["text"])
    result = evidence_matching.find_evidence(
        user, case, claim_local_id="A1709", proposition_local_id="P1709", reading_run_id=run.pk,
    )
    candidates = result["candidates"]
    assert len(candidates) == 1
    assert candidates[0]["match_method"] == "lexical"
    assert candidates[0]["locator"]["block_key"] == "s1:r3"
    assert "Permit Application" in candidates[0]["quote"]
    assert "HIDDEN_R-9999" not in candidates[0]["quote"]
    anchor = Anchor.objects.get(pk=candidates[0]["anchor_id"])
    assert "Transfers!A3:C3" in spreadsheet_label(anchor)

    # 2. Identifier + header query split between header ("Transfer > Status") and data cell ("Received R-1709").
    fact.text = "Transfer status shows received R-1709."
    fact.save(update_fields=["text"])
    matching = evidence_matching.read_claim_targets(
        case, claim_local_id="A1709", proposition_local_id="P1709", for_matching=True,
    )["propositions"][0]
    sheet_hits = link_ranked_matching.lexical(
        matching,
        {version.pk: run.pk},
        run.pk,
        set(),
        permitted_blocks=lambda r: evidence_matching._blocks(case, r),
        max_length=evidence_matching.PASSAGE_LIMIT,
    )
    assert len(sheet_hits) == 1
    assert "Received R-1709" in sheet_hits[0]["text"]
    assert "R-1710" not in sheet_hits[0]["text"]
    assert "SECRET_NOTE" not in sheet_hits[0]["text"]

    # 3. Hidden column value ("HIDDEN_R-9999") must never match or leak.
    fact.text = "Transfer status for HIDDEN_R-9999 was completed."
    fact.save(update_fields=["text"])
    hidden_result = evidence_matching.find_evidence(
        user, case, claim_local_id="A1709", proposition_local_id="P1709", reading_run_id=run.pk,
    )
    assert hidden_result["candidates"] == []
