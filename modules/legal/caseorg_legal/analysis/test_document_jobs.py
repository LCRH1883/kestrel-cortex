"""Exercise real intake, reading, job, citation and review against the synthetic vault."""

from uuid import uuid4

import pytest

from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.fixtures import statement_pdf, statement_xlsx, HANGUL_EMOJI
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401
from caseorg_core.documents.vault import sha256_of

from .document_models import DocumentJobItem, TransactionDecision
from .services.document_jobs import execute

BASE = "/api/proceedings/C1/intelligence/jobs"
CSV = b'Date,Description,Debit,Credit,Currency\r\n2025-01-12,"Item,\nsecond line",,10.25,CAD\r\n'


def start(client, *versions):
    payload = {"request_id": str(uuid4()), "sources": [
        {"label": v.evidence_item.label, "version": v.number} for v in versions
    ]}
    response = client.post(BASE, payload, format="json")
    assert response.status_code == 202, response.content
    assert client.post(BASE, payload, format="json").json() == response.json()
    pk = response.json()["id"]
    return f"{BASE}/{pk}", DocumentJobItem.objects.filter(job_id=pk).order_by("id")


def _horizontal_statement():
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    for day, label, amount, balance in (
        (1, "Studio deposit", "70.00", "1070.00"),
        (3, "Service fee", "-12.50", "1057.50"),
    ):
        pdf.add_page()
        for y in (15, 36, 56):
            pdf.line(10, y, 195, y)
        for x in (10, 195):
            pdf.line(x, 15, x, 56)
        for y, text in ((20, "Operation"), (24, "date"), (28, "Booked")):
            pdf.text(12, y, text)
        for x, label_text in zip((12, 45, 102, 147, 170), ("date", "Details", "Account", "Amount", "Balance")):
            pdf.text(x, 32, label_text)
        for x, text in zip((12, 45, 102, 147, 170), (f"2026-04-{day:02}", label, "Synthetic 1", amount, balance)):
            pdf.text(x, 42, text)
        pdf.text(12, 48, f"2026-04-{day + 1:02}")
        pdf.text(45, 48, "Separate memo with 21.75")
        pdf.text(45, 70, "Closing balance 1057.50")
    return bytes(pdf.output())


@pytest.mark.parametrize(("convention", "directions"), [
    ("credit_increases", ["credit", "debit"]),
    ("debit_increases", ["debit", "credit"]),
    (None, ["", ""]),
])
def test_horizontal_statement_uses_signed_amount_with_explicit_convention(user, client, convention, directions):
    version = ingest(user, _horizontal_statement(), "synthetic-signed.pdf")
    reading = process(version)
    assert reading.status == "ready"
    options = {"currency": "PLN"}
    if convention:
        options["convention"] = convention
    response = client.post(BASE, {
        "request_id": str(uuid4()), "sources": [
            {"label": version.evidence_item.label, "version": version.number, "options": options},
        ],
    }, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    execute(DocumentJobItem.objects.get(job_id=pk).pk)
    rows = client.get(f"{BASE}/{pk}/results").json()["rows"]
    assert len(rows) == 2
    for row, expected in zip(rows, (
        ("2026-04-01", "2026-04-02", "Studio deposit", "70.00", "1070.00"),
        ("2026-04-03", "2026-04-04", "Service fee", "-12.50", "1057.50"),
    ), strict=True):
        date, booked, description, quote, balance = expected
        values = row["values"]
        assert (values["date"], values["posting_date"], values["description"]) == (date, booked, description)
        assert (values["amount"], values["balance"], values["currency"]) == (quote.lstrip("-"), balance, "PLN")
        cell = row["cells"][values["column"]]
        block = reading.blocks.get(pk=row["block"])
        assert cell["value"] == block.text[cell["start"]:cell["end"]] == quote
    assert [row["values"]["direction"] for row in rows] == directions


@pytest.mark.parametrize("ruled", [True, False])
def test_statements_and_decisions(user, client, ruled, settings):
    versions = [ingest(user, data, name) for data, name in [
        (statement_pdf(ruled=ruled), "statement.pdf"), (statement_xlsx(), "synthetic.xlsx"), (CSV, "synthetic.csv")]]
    runs = [process(v) for v in versions]
    assert [r.status for r in runs] == ["ready"] * 3, [(r.error, r.failed_step) for r in runs]
    assert runs[2].blocks.last().line_end == 3
    assert all("Excluded" not in b.text for b in runs[1].blocks.all())
    assert runs[1].blocks.get(block_key="s1:r2").text.endswith("0007\t")
    url, items = start(client, *versions)
    for item in items:
        execute(item.pk)
        execute(item.pk)
    assert client.get(url).json()["state"] == "completed", client.get(url).json()
    rows = client.get(url+"/results").json()["rows"]
    assert len(rows) == 7
    assert [r["values"]["direction"] for r in rows[:4]] == ["credit", "debit", "credit", "debit"]
    assert rows[4]["values"]["description"] == HANGUL_EMOJI
    assert rows[5]["values"]["date"] == rows[5]["values"]["amount"] == ""
    search = client.get("/api/proceedings/C1/search", {"q": "second line", "kinds": "evidence_passage"})
    assert any(hit["url"].endswith(f"&row={rows[6]['block']}") for hit in search.json()["results"])
    assert rows[6]["values"]["description"] == "Item,\nsecond line"
    for row in (rows[0], rows[4], rows[6]):
        body = {"action": "accept", "values": {**row["values"], "currency": "CAD"}}
        route = f"{url}/results/{row['id']}/review"
        result = client.post(route, body, format="json")
        assert result.status_code == 200, result.content
        anchor = TransactionDecision.objects.get(anchor_id=result.json()["anchor"]).anchor
        assert anchor.quote == row["cells"][row["values"]["column"]]["value"]
        assert client.post(route, body, format="json").status_code == 409
    reject = f"{url}/results/{rows[1]['id']}/review"
    assert client.post(reject, {"action": "reject"}, format="json").status_code == 200
    url2, items = start(client, *versions)
    for item in items:
        execute(item.pk)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"tables"}
    assert len(client.get(url2+"/results?status=accepted").json()["rows"]) == 3
    assert len(client.get(url2+"/results?status=rejected").json()["rows"]) == 1
    for v in versions:
        assert sha256_of(v.blob.path) == v.blob.sha256
    assert client.get(url.replace("C1", "C2")).status_code == 404
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=versions[0].blob).update(status="revoked")
    assert client.get(url+"/results").status_code == 404
    assert client.post(reject, {"action": "reject"}, format="json").status_code == 404


@pytest.mark.parametrize(("operation", "feature", "data", "filename"), [
    ("statements", "tables", CSV, "statement.csv"),
    ("mentions", "entity-matching", b"Meeting on 14 March 2025.\n", "notes.md"),
])
def test_document_switch_stops_new_and_queued_work_but_allows_retry_after_reenable(
    user, client, settings, operation, feature, data, filename,
):
    version = ingest(user, data, filename)
    process(version)
    body = {"operation": operation, "request_id": str(uuid4()), "sources": [
        {"label": version.evidence_item.label, "version": version.number},
    ]}
    response = client.post(BASE, body, format="json")
    assert response.status_code == 202
    job = response.json()["id"]
    url = f"{BASE}/{job}"
    item = DocumentJobItem.objects.get(job_id=job)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {feature}
    assert client.post(BASE, {**body, "request_id": str(uuid4())}, format="json").status_code == 400
    execute(item.pk)
    source, = client.get(url).json()["sources"]
    assert (source["state"], source["reason_code"], source["processed"], source["can_retry"]) == (
        "failed", "feature_disabled", 0, False,
    )
    assert client.post(url+"/retry").status_code == 400
    history = client.get(BASE, {"operation": operation}).json()
    assert [entry["id"] for entry in history] == [job]
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = set()
    assert client.post(url+"/retry").status_code == 200
    execute(item.pk)
    assert client.get(url).json()["state"] == "completed"


def test_waiting_job_resumes_once_after_commit_and_pins_first_success(
    user, client, monkeypatch, django_capture_on_commit_callbacks
):
    from django.db import transaction
    from caseorg_core.extraction import jobs as extraction
    from .services import document_jobs as jobs

    v = ingest(user, CSV, "waiting.csv")
    earlier = v.extraction_runs.get()
    _, items = start(client, v)
    item = items.get()
    execute(item.pk)
    assert items.get().state == "waiting"
    queued = []
    monkeypatch.setattr(jobs, "async_task", lambda task, pk: queued.append((task, pk)))
    with django_capture_on_commit_callbacks(execute=True):
        with transaction.atomic():
            earlier.status = "ready"
            earlier.save(update_fields=["status"])
            transaction.set_rollback(True)
    assert not queued and items.get().state == "waiting"

    # Generations can finish out of order. Both publications precede the next analysis worker.
    first = extraction.queue_extraction(v)
    with django_capture_on_commit_callbacks(execute=True):
        extraction.run_extraction(first.pk)
        assert items.get().state == "waiting" and not queued
    assert items.get().state == "queued" and queued == [(jobs.TASK, item.pk)]
    with django_capture_on_commit_callbacks(execute=True):
        extraction.run_extraction(earlier.pk)
    assert queued == [(jobs.TASK, item.pk)]
    execute(item.pk)
    assert items.get().run_id == first.pk and items.get().state == "completed"


def test_cancel_wait_retry_and_stale(user, client):
    v = ingest(user, CSV, "statement.csv")
    url, items = start(client, v)
    item = items.get()
    execute(item.pk)
    assert items.get().state == "waiting"
    assert client.post(url+"/cancel").status_code == 200
    process(v)
    execute(item.pk)
    assert items.get().state == "cancelled"
    assert not item.rows.exists()
    url, items = start(client, v)
    item = items.get()
    execute(item.pk)
    from caseorg_core.extraction.jobs import queue_extraction
    queue_extraction(v)
    process(v)
    route = f"{url}/results/{item.rows.get().pk}/review"
    assert client.post(route, {"action": "reject"}, format="json").status_code == 409
    assert not TransactionDecision.objects.exists()


def test_checkpoint_timeout_recovery_and_cancel_during_publication(user, client, monkeypatch):
    from datetime import timedelta
    from django.utils import timezone
    from .services import document_jobs as jobs

    data = b"Date,Amount\n" + (b"2025-05-01,19.95\n" * 501)
    v = ingest(user, data, "long.csv")
    process(v)
    url, items = start(client, v)
    pk = items.get().pk
    execute(pk)
    assert items.get().cursor == 500 and items.get().rows.count() == 499
    assert not client.get(url+"/results").json()["rows"]
    items.update(state="running", lease=uuid4(), updated_at=timezone.now()-timedelta(hours=1))
    jobs.reconcile()
    assert items.get().state == "queued"
    execute(pk)
    assert items.get().rows.count() == 501
    page = client.get(url+"/results").json()
    next_page = client.get(url+"/results", {"cursor": page["next"]}).json()
    assert len(page["rows"]) == 50 and next_page["rows"][0]["id"] > page["next"]
    assert page["rows"][0]["values"]["direction"] == ""

    url, items = start(client, v)
    original = jobs.rows_for
    def cancel(item, blocks):
        jobs.change(item.job, "cancel")
        return original(item, blocks)
    monkeypatch.setattr(jobs, "rows_for", cancel)
    execute(items.get().pk)
    assert items.get().state == "cancelled" and not items.get().rows.exists()


def test_validate_amount_and_request_identity(user, client):
    v = ingest(user, CSV, "money.csv")
    process(v)
    url, items = start(client, v)
    item = items.get()
    execute(item.pk)
    row = client.get(url+"/results").json()["rows"][0]
    route = f"{url}/results/{row['id']}/review"
    for bad in [{"column": 25}, {"amount": "-100"}, {"currency": "$"}, {"direction": ""}, {"date": "1/2/03"}]:
        body = {"action": "accept", "values": {**row["values"], **bad}}
        assert client.post(route, body, format="json").status_code == 400
    assert not TransactionDecision.objects.exists()
    item.state = "failed"
    item.save()
    assert client.post(url+"/retry").json()["state"] == "queued"


def _payload_bytes(query, *fields):
    """PostgreSQL datum sizes for the named columns, excluding indexes and row overhead."""
    from django.db.models import F, Func, IntegerField, Sum

    sizes = [Func(F(field), function="pg_column_size", output_field=IntegerField()) for field in fields]
    return query.aggregate(size=Sum(sum(sizes)))["size"] or 0


def _peak_rss_kib():
    """Lifetime high-water marks. Run the single benchmark in a fresh pytest process."""
    import sys

    try:
        import resource
    except ImportError:
        return None
    scale = 1024 if sys.platform == "darwin" else 1
    return {name: resource.getrusage(who).ru_maxrss // scale for name, who in [
        ("pytest", resource.RUSAGE_SELF), ("children", resource.RUSAGE_CHILDREN),
    ]}


def _accuracy(rows, expected):
    from collections import Counter

    from .services.transactions import suggest

    actual = []
    exact_quotes = 0
    for row in rows:
        proposal = suggest(row)
        actual.append((row.block.page, proposal["date"], proposal["description"],
                       proposal["direction"], proposal["amount"]))
        if proposal["column"] is not None:
            cell = row.cells[proposal["column"]]
            if "start" in cell and row.block.text[cell["start"]:cell["end"]] == cell["value"]:
                exact_quotes += 1
    correct = sum((Counter(actual) & Counter(expected)).values())
    metrics = {"expected": len(expected), "proposed": len(actual), "exact_rows": correct,
               "exact_amount_spans": exact_quotes, "precision": correct / max(1, len(actual)),
               "recall": correct / len(expected)}
    assert actual == expected, metrics
    assert exact_quotes == len(expected), metrics
    return metrics


def test_statement_baseline(user, client):
    """Run this test alone with pytest -s. Only correctness, never speed, gates acceptance."""
    import json
    import os
    import platform
    from importlib.metadata import version as package_version
    from time import perf_counter, process_time

    from django.db import connection

    from caseorg_core.ai.services.embeddings import hybrid_retrieve
    from caseorg_core.extraction.tests import base
    from caseorg_core.search.service import search
    from .services.transactions import RULE, suggest

    payload = statement_pdf(pages=50)
    expected = [(page, *entry) for page in range(1, 51) for entry in [
        ("2025-02-10", "Deposit", "credit", "500.00"),
        ("2025-02-11", "Repair", "debit", "210.00"),
        ("2025-02-13", "Refund", "credit", "35.00"),
        ("2025-02-14", "Supplies", "debit", "87.19"),
    ]]
    children_start = os.times()
    cpu_start = process_time()
    start_time = perf_counter()
    version = ingest(user, payload, "baseline.pdf")
    ingested = perf_counter()
    run = process(version)
    assert run.page_count == 50 and run.status == "ready"
    extracted = perf_counter()
    url, items = start(client, version)
    item = items.get()
    for _ in range(10):
        execute(item.pk)
    assert items.get().state == "completed"
    mapped = perf_counter()
    proceeding = item.job.proceeding
    hit = search(user, proceeding, "Supplies", kinds=["evidence_passage"])["results"][0]
    searched = perf_counter()
    passage = hybrid_retrieve(user, proceeding, "Supplies")[0]
    retrieved = perf_counter()

    # Verify navigation through the scoped reader and block APIs for both retrieval paths.
    label = version.evidence_item.label
    assert hit["url"] == f"/c/C1/read/{label}?v={version.number}&page={hit['page']}"
    reader = client.get(base(version) + "/reader").json()
    assert reader["run"]["id"] == run.pk and reader["citable"]
    for result, block_id in [(hit, hit["locator"]["block_id"]), (passage, passage["block_id"])]:
        block = client.get(f"/api/proceedings/C1/blocks/{block_id}").json()
        assert block["label"] == result["label"] == label
        assert block["version"] == result["version"] == version.number
        assert block["page"] == result["page"] and "Supplies" in block["text"]
    navigated = perf_counter()

    rows = list(item.rows.select_related("block", "item").order_by("pk"))
    accuracy = _accuracy(rows, expected)
    last = rows[-1]
    values = {**suggest(last), "currency": "CAD", "confirmed": True}
    checked = perf_counter()
    response = client.post(f"{url}/results/{last.pk}/review", {"action": "accept", "values": values}, format="json")
    assert response.status_code == 200, response.content
    anchor = client.get(f"/api/proceedings/C1/anchors/{response.json()['anchor']}").json()
    assert anchor["quote"] == "87.19" and anchor["alignment"]["status"] == "resolved"
    assert anchor["run"]["id"] == run.pk and anchor["locator"]["page"] == 50
    segment = anchor["segments"][0]
    assert segment["block_id"] == last.block_id and segment["rects"]
    cell = last.cells[values["column"]]
    assert (segment["start"], segment["end"]) == (cell["start"], cell["end"])
    anchored = perf_counter()
    cpu_seconds = process_time() - cpu_start
    children = os.times()
    child_cpu = children.children_user + children.children_system - children_start.children_user - children_start.children_system
    peak = _peak_rss_kib()

    assert sha256_of(version.blob.path) == version.blob.sha256
    timings = {"intake": ingested - start_time, "extraction": extracted - ingested,
               "mapping": mapped - extracted, "search": searched - mapped, "offline_retrieval": retrieved - searched,
               "navigation": navigated - retrieved, "accuracy_check": checked - navigated,
               "review_anchor_roundtrip": anchored - checked}
    print("M0 statement benchmark", json.dumps({
        "system": [platform.system(), platform.release(), platform.machine(), platform.python_version()],
        "packages": {pkg: package_version(pkg) for pkg in ["Django", "pdfplumber", "pdfminer.six", "fpdf2"]},
        "postgresql": connection.pg_version, "profile": run.profile, "rule": RULE, "pages": run.page_count,
        "accuracy": accuracy, "wall_seconds": {key: round(value, 4) for key, value in timings.items()},
        "cpu_seconds": {"pytest": round(cpu_seconds, 4), "children": round(child_cpu, 4)},
        "peak_rss_kib": peak, "stored_bytes": {
            "source": version.blob.size,
            "rendition_files": sum(r.blob.size for r in run.outputs.select_related("blob")),
            "block_payload": _payload_bytes(run.blocks, "text", "search_text", "geometry", "words"),
            "row_payload": _payload_bytes(item.rows, "headers", "cells", "locator", "fingerprint", "source_key"),
        },
    }, sort_keys=True))


def test_statement_mixed_layout_holdout(user, client):
    """Independent one-page layout with alternate headings, reversed amounts and unrelated text."""
    from fpdf import FPDF

    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    for border, records in [
        (1, [("2026-05-01", "Adjustment", "1,240.70", ""), ("2026-05-03", "Two parts", "", "3.05")]),
        (0, [("2026-06-13", "Service", "", "1"), ("2026-06-17", "Rebate", "4.51", "")]),
    ]:
        heading = ("Transaction Date", "Details", "Deposits", "Withdrawals")
        for i, record in enumerate([heading, *records]):
            for j, (value, width) in enumerate(zip(record, [43, 60, 35, 35])):
                doc.cell(width, 8, text=value, border=border, align="R" if i and j >= 2 else "L")
            doc.ln(8)
        doc.ln(16)
        doc.cell(0, 8, text="Account summary for 2026. Closing balance 2,418.44")
        doc.ln(18)
    version = ingest(user, bytes(doc.output()), "mixed-layout.pdf")
    assert process(version).status == "ready"
    _, items = start(client, version)
    item = items.get()
    execute(item.pk)
    assert items.get().state == "completed"
    metrics = _accuracy(item.rows.select_related("block", "item").order_by("pk"), [
        (1, "2026-05-01", "Adjustment", "credit", "1240.70"),
        (1, "2026-05-03", "Two parts", "debit", "3.05"),
        (1, "2026-06-13", "Service", "debit", "1"),
        (1, "2026-06-17", "Rebate", "credit", "4.51"),
    ])
    print("M0 mixed-layout holdout", metrics)
