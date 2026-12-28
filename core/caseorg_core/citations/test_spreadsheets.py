"""Exact spreadsheet locations in citations, search hits and linked work."""

import pytest

from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.fixtures import statement_xlsx
from caseorg_core.extraction.test_opendocument_layout import ledger
from caseorg_core.extraction.tests import anchor, base, client, ingest, process, user  # noqa: F401 (fixtures)

from .models import Anchor
from .services import spreadsheet_label
from .spreadsheets import sheet_reference


@pytest.fixture
def workbook(user, request):
    kind = getattr(request, "param", "xlsx")
    version = ingest(user, ledger() if kind == "ods" else statement_xlsx(), "statement." + kind)
    assert process(version).status == "ready"
    return version


def cite(client, version, row="s1:r2", first=2, last=2):
    block = version.extraction_runs.get().blocks.get(block_key=row)
    cells = block.geometry["cells"]
    response = anchor(client, version, block=row, start=cells[first][0], end=cells[last][1])
    assert response.status_code == 201, response.content
    return response.json()


def test_a1_labels_and_bulk_loading(client, workbook, django_assert_num_queries):
    assert sheet_reference("O'Brien March", "AA12") == "'O''Brien March'!AA12"
    single = cite(client, workbook)
    assert single["locator_label"] == "거래!C2"
    assert single["locator"]["sheet_ranges"][0]["ranges"] == ["C2"]
    assert single["quote"] == "10.25"
    row = workbook.extraction_runs.get().blocks.get(block_key="s1:r2")
    start, end = (len(row.text[:index].encode("utf-16-le")) // 2 for index in row.geometry["cells"][2])
    browser = anchor(client, workbook, block=row.block_key, start=start, end=end, units="utf16").json()
    assert browser["locator_label"] == single["locator_label"]
    # B includes an emoji. Skip the empty D column instead of silently quoting it.
    multiple = cite(client, workbook, first=1, last=5)
    assert multiple["locator_label"] == "거래!B2:C2, 거래!E2:F2"
    instance = Anchor.objects.select_related("version").get(pk=multiple["id"])
    blocks = instance.run.blocks.in_bulk()
    with django_assert_num_queries(0):
        assert spreadsheet_label(instance, blocks=blocks) == multiple["locator_label"]
        assert spreadsheet_label(instance, blocks={}) == ""
    row = blocks[multiple["segments"][0]["block_id"]]
    row.run_id += 1
    assert spreadsheet_label(instance, blocks=blocks) == ""


def test_csv_multiline_multiple_rows_and_wide_columns(user, client):
    cells = [f"Col{i}" for i in range(27)]
    values = ['"Entry\nwith newline"', *(["blank"] * 25), "end"]
    version = ingest(user, (",".join(cells) + "\n" + ",".join(values)).encode(), "wide.csv")
    run = process(version)
    segments = [{"block": b.block_key, "start": b.geometry["cells"][26][0], "end": len(b.text)}
                for b in run.blocks.order_by("order")]
    result = anchor(client, version, segments=segments).json()
    assert result["quote"] == "Col26\nend"
    assert result["locator_label"] == "CSV!AA1 (line 1), CSV!AA2 (lines 2–3)"


def test_direct_cell_link_from_search(user, client):
    source = "Type,Description,Amount\nrefundable,Maße 거래 😀 refund,8901.55\n".encode()
    version = ingest(user, source, "search.csv")
    block = process(version).blocks.get(block_key="s1:r2")
    for mode, phrase, address in (("literal", "8901.55", "C2"), ("text", "거래", "B2"), ("text", "refund", "B2")):
        response = client.get("/api/proceedings/C1/search", {"q": phrase, "mode": mode})
        hit = next(h for h in response.json()["results"] if h["kind"] == "evidence_passage")
        assert hit["locator"]["label"] == f"CSV!{address} (line 2)"
        assert hit["locator"]["kind"] == "sheet_row"
        assert hit["url"].endswith(f"?v=1&cell={address}&row={block.pk}")
        assert hit["quote"] == phrase
        assert any(hit["excerpt"][a:b] == phrase for a, b in hit["highlights"])
        assert block.text[hit["locator"]["start"]:hit["locator"]["end"]] == phrase


@pytest.mark.parametrize("workbook", ["xlsx", "ods"], indirect=True)
def test_notes_comments_tasks_and_chronology_keep_cell_and_anchor(client, workbook):
    citation = cite(client, workbook)
    identifier = citation["id"]
    label = workbook.evidence_item.label
    expected_url = f"/c/C1/read/{label}?v=1&anchor={identifier}"
    for fmt in ("markdown", "docx"):
        response = client.post("/api/proceedings/C1/drafts/from-source",
                               {"anchor_ids": [identifier], "format": fmt}, format="json")
        assert response.status_code == 201, response.content
        draft = response.json()
        assert "거래!C2" in draft["content"]
        assert draft["links"][0]["page_label"] == "거래!C2"
        assert draft["links"][0]["open_url"] == expected_url

    comment = client.post(f"{base(workbook)}/comments", {"anchor_id": identifier, "body": "Check amount"},
                          format="json").json()
    assert comment["anchor"]["locator_label"] == "거래!C2"
    note = client.post(f"/api/proceedings/C1/comments/{comment['id']}/save-as-note", {}, format="json").json()
    assert "거래!C2" in note["draft_title"]
    event = client.post("/api/proceedings/C1/events", {
        "description": "Synthetic ledger entry", "precision": "day", "date_start": "2025-03-01",
        "source": {"anchor_id": identifier},
    }, format="json")
    assert event.status_code == 201, event.content
    source = event.json()["accounts"][0]["source"]
    assert source["where"] == "거래!C2" and source["anchor_id"] == identifier

    request = {"title": "Check row", "anchor_id": identifier, "evidence_label": label}
    task = client.post("/api/proceedings/C1/tasks", request, format="json").json()
    assert task["source_url"] == expected_url
    assert task["source_label"] == f"{label} · 거래!C2"
    assert client.post("/api/proceedings/C2/tasks", request, format="json").status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=workbook.evidence_item).update(status="revoked")
    assert client.post("/api/proceedings/C1/tasks", request, format="json").status_code == 404
    assert client.patch(f"/api/proceedings/C1/tasks/{task['id']}", {"anchor_id": identifier}, format="json").status_code == 404
    assert client.get(f"/api/proceedings/C1/tasks/{task['id']}").json()["source_label"] == label


def test_ods_row_and_anchor_reopen_the_exact_reading(client, user):
    from caseorg_core.extraction import jobs

    version = ingest(user, ledger(), "mixed.ods")
    run = process(version)
    block = run.blocks.get(block_key="s1:r2")
    citation = cite(client, version)
    link = f"{base(version)}/reader"
    model = client.get(link).json()
    assert model["kind"] == "other" and model["kind_help"] == "OpenDocument spreadsheet"
    assert model["blocks"][1]["cells"] == block.geometry["cells"]
    assert client.get(link, {"sample": "1"}).json()["sample"][1]["cells"] == ["2026-04-02", "", "10.25"]
    jobs.queue_extraction(version)
    later = process(version)
    assert later.status == "ready" and later.pk != run.pk
    assert client.get(link).json()["run"]["id"] == later.id
    for query in ({"anchor": citation["id"]}, {"row": block.id}):
        pinned = client.get(link, query).json()
        assert pinned["historical"] and not pinned["citable"] and pinned["run"]["id"] == run.id
        assert client.get(link.replace("C1", "C2"), query).status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item).update(status="revoked")
    assert client.get(link, {"anchor": citation["id"]}).status_code == 404
