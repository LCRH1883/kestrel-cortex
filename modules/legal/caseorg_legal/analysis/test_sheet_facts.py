import csv
import io

import pytest
from openpyxl import Workbook

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import spreadsheet_label
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion, SuggestionRun
from .services import fact_grounding, fact_model, fact_sources, suggestion_runs, suggestions

SPAN = "On 14 March I promised to pay by 30 April."
URL = "/api/proceedings/C1/intelligence/facts"


def spreadsheet(kind):
    if kind == "csv":
        source = io.StringIO()
        csv.writer(source).writerow(["😀 notes", SPAN, "=SUM(1+1)"])
        return source.getvalue().encode()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "기록"
    sheet.append(["😀 notes", SPAN, "=SUM(1+1)", "PRIVATE"])
    sheet.column_dimensions["D"].hidden = True
    source = io.BytesIO()
    workbook.save(source)
    return source.getvalue()


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_sheet_scan_cites_one_cell_without_reading_formula_or_neighbor(client, user, settings, monkeypatch, kind):
    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)
    seen = []

    def extract(self, passage, *, exact):
        assert exact
        seen.append(passage)
        if passage != SPAN:
            return {"schema": fact_grounding.SCHEMA, "claims": []}
        return fact_model._groundable(passage, {"extractions": [{
            "promise": SPAN, "promise_attributes": {"stance": "reported", "action": "promised to pay"},
        }]}, exact=exact)

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", extract)
    version = ingest(user, spreadsheet(kind), f"synthetic.{kind}")
    assert process(version).status == "ready"
    result = client.post(URL, {"label": version.evidence_item.label, "version": version.number}, format="json")
    assert result.status_code == 202, result.data
    run_id = result.data["run_id"]
    suggestion_runs.execute(run_id)
    job = SuggestionRun.objects.get(run_id=run_id)
    assert (job.status, job.created_count) == ("done", 1), job.error
    assert seen == ["😀 notes", SPAN]
    row = GraphSuggestion.objects.get(run_id=run_id)
    detail = suggestions.detail(Proceeding.objects.get(code="C1"), user, row.local_id)
    citation, = detail["citations"]
    assert citation["quote"] == SPAN
    from caseorg_core.citations.models import Anchor
    pinned = Anchor.objects.get(pk=citation["anchor_id"])
    assert pinned.segments[0]["start"] == len("😀 notes\t")
    assert "B1" in spreadsheet_label(pinned)


def test_sheet_replies_refuse_other_cells_and_fuzzy_offsets(user):
    proceeding = Proceeding.objects.get(code="C1")
    version = ingest(user, spreadsheet("csv"), "synthetic.csv")
    block = process(version).blocks.get()
    first = fact_sources.read_window(user, proceeding, version_id=version.pk, block_id=block.pk)
    second = fact_sources.read_window(
        user, proceeding, version_id=version.pk, block_id=block.pk, start=first.next_start,
    )
    output = fact_model._groundable(SPAN, {"extractions": [{
        "promise": SPAN, "promise_attributes": {"stance": "reported", "action": "promised to pay"},
    }]})
    with pytest.raises(fact_grounding.GroundingError):
        fact_sources.validate_reply(user, proceeding, first, output)
    output["claims"][0]["fields"]["action"]["start"] += 1
    with pytest.raises(fact_grounding.GroundingError, match="does not match"):
        fact_sources.validate_reply(user, proceeding, second, output)


def test_xlsx_adapter_does_not_expose_cells_from_a_hidden_content_reading():
    from types import SimpleNamespace

    values = ("=42", "private note", "visible note", "#DIV/0!", "x" * (fact_grounding.WINDOW_CHARS + 1))
    cells = []
    start = 0
    for value in values:
        cells.append([start, start + len(value)])
        start += len(value) + 1
    geometry = {"sheet": 1, "row": 1, "cells": cells, "attributes": {
        "A": {"type": "f", "cached": "42"}, "B": {"type": "s", "hidden": True},
        "C": {"type": "s"}, "D": {"type": "e"}, "E": {"type": "s"},
    }}
    block = SimpleNamespace(pk=7, block_type="sheet_row", block_key="s1:r1", text="\t".join(values), geometry=geometry)
    version = SimpleNamespace(kind="xlsx")
    window, continuation = fact_sources._sheet_window(version, block, 0)
    assert (window.start, window.text, continuation) == (cells[2][0], "visible note", None)
    block.geometry["cells"][2][0] += 1
    with pytest.raises(fact_sources.AnalysisError, match="reading changed"):
        fact_sources._sheet_window(version, block, 0)
