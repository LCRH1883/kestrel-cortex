"""Section citations keep their own reading, preview and displayed copy when a newer reading is published."""

import pytest

from . import fixtures, jobs
from .models import ExtractionRun, Rendition
from .tests import anchor, base, client, docx_version, html_version, ingest, md_version, process, user  # noqa: F401


def cite(client, version, block):
    result = anchor(client, version, block=block.block_key, start=0, end=len(block.text))
    assert result.status_code == 201, result.content
    return result.json()


@pytest.mark.parametrize("fixture", ["docx_version", "html_version", "md_version"])
def test_section_opens_the_same_block_and_reading_after_retry(request, fixture, client):
    version = request.getfixturevalue(fixture)
    first = version.extraction_runs.get()
    block = first.blocks.filter(page__isnull=True).order_by("order").first()
    pinned = cite(client, version, block)
    params = {"anchor": pinned["id"]}
    reader = f"{base(version)}/reader"
    assert client.get(reader, params).json()["historical"] is False
    second = jobs.retry(first)
    jobs.run_extraction(second.id)
    latest = client.get(reader).json()
    assert latest["run"]["id"] == second.id and latest["citable"]
    result = client.get(reader, params).json()
    assert result["historical"] and not result["citable"] and result["run"]["id"] == first.id
    assert result["blocks"][0]["id"] == block.id and result["blocks"][0]["text"] == pinned["quote"]
    assert block.id != latest["blocks"][0]["id"]
    if fixture == "html_version":
        url = result["preview"]["url"]
        assert url and f"anchor={pinned['id']}" in url
        original = client.get(url)
        assert original.status_code == 200
        assert original.content == first.outputs.get(kind=Rendition.Kind.SAFE_HTML).blob.path.read_bytes()
        assert "sandbox" in original["Content-Security-Policy"]
        assert client.get(url.replace("/C1/", "/C2/")).status_code == 404
    if fixture == "docx_version":
        assert result["rendition"]["id"] == first.rendition_id
        pages = client.get(f"{base(version)}/text", {**params, "page": 1}).json()
        assert pages["historical"] and pages["run"]["id"] == first.id
        pdf = client.get(f"{base(version)}/file", {**params, "copy": "reading"})
        assert b"".join(pdf.streaming_content) == first.rendition.blob.path.read_bytes()


def test_older_word_citation_uses_its_own_bytes_not_a_similar_rendering(user, client, docx_version):
    version = docx_version
    old = version.extraction_runs.get()
    cell = old.blocks.filter(block_type="table_cell").order_by("order").first()
    pinned = cite(client, version, cell)
    assert pinned["locator_label"].startswith("table 1, row 1, column 1")
    other_pdf = ingest(user, fixtures.statement_pdf(ruled=False), "other-rendering.pdf")
    alternate = Rendition.objects.create(source_version=version, blob=other_pdf.blob, kind=Rendition.Kind.FIXED_PDF,
                                          pipeline_version="fixture")
    ExtractionRun.objects.create(version=version, generation=2, profile="fixture", status=ExtractionRun.Status.READY,
                                 page_count=1, rendition=alternate)
    for who, data in [({"anchor": pinned["id"]}, old.rendition.blob), ({}, alternate.blob)]:
        response = client.get(f"{base(version)}/file", {**who, "copy": "reading"})
        assert b"".join(response.streaming_content) == data.path.read_bytes()


def test_unrelated_or_wrong_case_anchors_cannot_select_readings(client, docx_version, html_version, md_version):
    block = md_version.extraction_runs.get().blocks.filter(page__isnull=True).order_by("order").first()
    out = {"anchor": cite(client, md_version, block)["id"]}
    for version, actions in [(docx_version, ("reader", "file?copy=reading", "text?page=1")),
                             (html_version, ("reader", "preview"))]:
        for action in actions:
            path = f"{base(version)}/{action}"
            assert client.get(path + ("&" if "?" in path else "?") + f"anchor={out['anchor']}").status_code == 404
    assert client.get(f"{base(md_version)}/reader".replace("/C1/", "/C2/"), out).status_code == 404
    assert client.get(f"{base(md_version)}/reader", {"anchor": "broken"}).status_code == 400


def test_nested_word_and_html_table_citations_have_logical_positions(client, user):
    from io import BytesIO

    from docx import Document

    doc = Document()
    table = doc.add_table(rows=1, cols=1).cell(0, 0).add_table(rows=1, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Label"
    table.cell(0, 2).text = "April"
    stream = BytesIO()
    doc.save(stream)
    web = b'<table><tr><th colspan="2">Label</th><td>April</td></tr></table>'
    for raw, name, expected in [
        (stream.getvalue(), "nested.docx", "table 1, row 1, column 1 / table 1, row 1, column 3"),
        (web, "saved.html", "table 1, row 1, column 3"),
    ]:
        version = ingest(user, raw, name)
        block = process(version).blocks.get(block_type="table_cell", text="April")
        result = cite(client, version, block)
        assert result["locator_label"] == expected
        assert result["page_start"] is None and result["locator"]["kind"] == "section"


def test_link_to_finished_text_under_review_opens_but_failure_is_never_a_substitute(client, md_version):
    version = md_version
    run = version.extraction_runs.get()
    block = run.blocks.filter(page__isnull=True).order_by("order").first()
    params = {"anchor": cite(client, version, block)["id"]}
    path = f"{base(version)}/reader"
    version.extraction_runs.update(status=ExtractionRun.Status.NEEDS_REVIEW)
    response = client.get(path, params)
    assert response.status_code == 200 and not response.json()["citable"]
    version.extraction_runs.update(status=ExtractionRun.Status.FAILED)
    assert client.get(path, params).status_code == 404
