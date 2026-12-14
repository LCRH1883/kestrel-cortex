"""Synthetic financial reviews, including adversarial inputs, remapping and later readings."""

from uuid import uuid4

import pytest

from caseorg_core.extraction.fixtures import statement_pdf
from caseorg_core.extraction.jobs import queue_extraction
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.documents.vault import sha256_of

from .document_models import DocumentJobItem, TransactionDecision
from .services.document_jobs import execute
from .services.transactions import parse_date, parse_money
from .test_document_jobs import BASE, CSV, start


def configured(client, version, options):
    body = {"request_id": str(uuid4()), "sources": [
        {"label": version.evidence_item.label, "version": version.number, "options": options}
    ]}
    response = client.post(BASE, body, format="json")
    assert response.status_code == 202, response.content
    job = response.json()["id"]
    item = DocumentJobItem.objects.get(job_id=job)
    execute(item.pk)
    item.refresh_from_db()
    assert item.state == "completed", item.reason
    return f"{BASE}/{job}", item, body


def test_page_context_stays_out_of_mapped_rows_across_worker_checkpoints(user, client):
    from caseorg_core.extraction.fixtures import paginated_statement_pdf

    version = ingest(user, paginated_statement_pdf(), "activity.pdf")
    assert process(version).status == "ready"
    url, items = start(client, version)
    item = items.get()
    execute(item.pk)
    item.refresh_from_db()
    assert item.state == "queued" and item.cursor == 5
    execute(item.pk)
    item.refresh_from_db()
    assert item.state == "completed" and item.rows.count() == 12
    sample = client.get(f"{url}/layout/{item.pk}").json()["sample"]
    assert len(sample) == 24 and sum(bool(r.get("gap")) for r in sample) == 1
    assert sample[0]["page"] == 1 and sample[-1]["page"] == 6
    assert sample[-1]["kind"] == "possible footer" and sample[-1]["outside"]
    assert "quote reference" in sample[-1]["cells"][0]
    assert any(r["kind"] == "repeated header" for r in sample)
    assert not item.rows.filter(locator__contains=":text:").exists()
    assert len({r["locator"] for r in sample}) == 24


def test_wrapped_memo_and_loose_footer_are_only_context_even_with_explicit_mapping(user, client):
    from fpdf import FPDF

    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    for y, values in enumerate([
        ("Date", "Memo", "Debit"),
        ("2026-04-10", "Materials", "41.24"),
        ("", "second delivery", ""),
        ("Date", "Memo", "Debit"),
        ("2026-04-11", "Repair", "33.08"),
    ]):
        for x, value in zip([10, 65, 145], values):
            if value:
                doc.text(x, 15 + y * 7, value)
    doc.text(10, 255, "Balance on 2026-04-11 - 1034.51")
    version = ingest(user, bytes(doc.output()), "wrapped.pdf")
    assert process(version).status == "ready"
    url, item, _ = configured(client, version, {
        "header_row": 1, "mapping": {"date": 0, "description": 1, "debit": 2},
    })
    sample = client.get(f"{url}/layout/{item.pk}").json()["sample"]
    assert [r["kind"] for r in sample] == [
        "header", "transaction", "possible continuation", "repeated header", "transaction", "possible footer",
    ]
    rows = client.get(url + "/results").json()["rows"]
    assert [(row["values"]["description"], row["values"]["amount"]) for row in rows] == [
        ("Materials", "41.24"), ("Repair", "33.08"),
    ]
    assert sample[2]["cells"][1] == "second delivery" and sample[-1]["outside"]


def test_remap_and_reconcile(user, client):
    source = (b"Bank statement\nWhen,Value date,Reference,Narrative,Out,In,Balance\n"
              b"03/04/2025,04/04/2025,009,Travel,10.05,,89.95\n"
              b"04/04/2025,04/04/2025,009,Rebate,,5.50,95.45\n"
              b"Total,,,Check,10.05,5.50,95.45\n")
    version = ingest(user, source, "mapping.csv")
    process(version)
    options = {"name": "Monthly", "date_order": "dmy", "currency": "CAD", "header_row": 2,
               "mapping": {"date": 0, "posting_date": 1, "account": 2, "description": 3,
                           "debit": 4, "credit": 5, "balance": 6},
               "opening": "100.00", "closing": "95.45", "convention": "credit_increases"}
    url, item, body = configured(client, version, options)
    assert item.source_hash == sha256_of(version.blob.path)
    assert client.post(BASE, body, format="json").status_code == 202
    body["sources"][0]["options"]["date_order"] = "mdy"
    assert client.post(BASE, body, format="json").status_code == 400
    preview = client.get(f"{url}/layout/{item.pk}").json()
    assert [r["kind"] for r in preview["sample"]] == ["before header", "header", "transaction", "transaction", "context"]
    assert preview["templates"][0]["name"] == "Monthly"
    assert "opening" not in preview["templates"][0] and "closing" not in preview["templates"][0]
    rows = client.get(url+"/results").json()["rows"]
    assert len(rows) == 2
    assert rows[0]["values"] == {"date": "2025-04-03", "posting_date": "2025-04-04",
                                 "account": "009", "balance": "89.95", "description": "Travel", "direction": "debit",
                                 "currency": "CAD", "amount": "10.05", "column": 4}
    for row in rows:
        assert client.get(url).json()["sources"][0]["balance"]["status"] == "incomplete"
        result = client.post(f"{url}/results/{row['id']}/review",
                             {"action": "accept", "values": row["values"]}, format="json")
        assert result.status_code == 200, result.content
    balance = client.get(url).json()["sources"][0]["balance"]
    assert balance == {"credit": "5.5000", "debit": "10.0500", "residual": "0.0000", "status": "balanced",
                       "currency": "CAD", "accepted": 2, "unreviewed": 0}
    assert TransactionDecision.objects.first().provenance["account"] == "009"
    queue_extraction(version)
    process(version)
    url2, _, _ = configured(client, version, options)
    records = client.get(url2+"/results?status=accepted").json()["rows"]
    assert len(records) == 2
    assert client.post(f"{url2}/results/{records[0]['id']}/review", {"action": "reject"}, format="json").status_code == 409
    assert TransactionDecision.objects.count() == 2


def test_zero_in_an_unused_money_column_does_not_hide_the_transaction(user, client):
    data = (b"Date,Description,Debit,Credit,Currency\n"
            b"2025-01-10,Repair,12.00,0.00,CAD\n"
            b"2025-01-11,Refund,0,5.25,CAD\n"
            b"2025-01-12,No amount,0,0.00,CAD\n"
            b"2025-01-13,Ambiguous,3.00,3.00,CAD\n"
            b"2025-01-14,Unknown,missing,3.00,CAD\n"
            b"2025-01-15,Signed amount,-3.00,0,CAD\n")
    version = ingest(user, data, "zero-placeholders.csv")
    process(version)
    url, items = start(client, version)
    execute(items.get().pk)
    proposals = client.get(f"{url}/results").json()["rows"]
    assert [(v["direction"], v["amount"], v["column"]) for v in (r["values"] for r in proposals)] == [
        ("debit", "12.00", 2), ("credit", "5.25", 3), ("", "", None),
        ("", "", None), ("", "", None), ("", "3.00", 2),
    ]
    for row in proposals[:2]:
        response = client.post(f"{url}/results/{row['id']}/review",
                               {"action": "accept", "values": row["values"]}, format="json")
        assert response.status_code == 200, response.content
    assert list(TransactionDecision.objects.order_by("pk").values_list("anchor__quote", flat=True)) == ["12.00", "5.25"]


def test_changed_source_and_invalid_reviews(user, client):
    version = ingest(user, CSV, "source.csv")
    process(version)
    url, items = start(client, version)
    item = items.get()
    execute(item.pk)
    row = client.get(url+"/results").json()["rows"][0]
    route = f"{url}/results/{row['id']}/review"
    for bad in (None, {}, {"action": "accept"}, {"action": "accept", "values": None},
                {"action": "accept", "values": []}):
        assert client.post(route, bad, format="json").status_code == 400
    for bad in ({"amount": "NaN"}, {"balance": "Infinity"}, {"column": 1, "confirmed": True},
                {"amount": "12.345"}, {"direction": "debit"}, {"posting_date": "2025-02-30"}):
        request = {"action": "accept", "values": {**row["values"], **bad}}
        assert client.post(route, request, format="json").status_code == 400
    body = {"action": "accept", "values": {**row["values"], "amount": "12.345", "confirmed": True}}
    response = client.post(route, body, format="json")
    assert response.status_code == 200
    assert response.json()["original"]["amount"] == "10.25"
    decision = TransactionDecision.objects.get()
    assert decision.anchor.quote == "10.25"
    other = ingest(user, CSV, "other.csv")
    process(other)
    url2, items2 = start(client, other)
    execute(items2.get().pk)
    # A mismatched imported fingerprint must never expose the first document's review.
    TransactionDecision.objects.filter(pk=decision.pk).update(fingerprint=items2.get().rows.get().fingerprint)
    assert not client.get(url2+"/results?status=accepted").json()["rows"]
    assert not client.get(url2+"/results").json()["rows"][0]["anchor"]


def test_pdf_manual_columns(user, client):
    version = ingest(user, statement_pdf(), "manual.pdf")
    process(version)
    options = {"pdf": {"crop": [0.04, 0.03, 0.90, 0.21], "columns": [0.245, 0.56, 0.71]}, "header_row": 1}
    url, _, _ = configured(client, version, options)
    rows = client.get(url+"/results").json()["rows"]
    assert [r["values"]["direction"] for r in rows] == ["credit", "debit", "credit", "debit"]
    assert all("box" in row["cells"][row["values"]["column"]] for row in rows)


def test_invalid_layout_and_missing_items(user, client):
    v = ingest(user, CSV, "source.csv")
    other = ingest(user, CSV, "other.csv")
    for options in ({"pdf": {"crop": [1, 0, 0, 1]}}, {"pdf": {"columns": [0.5]}}, {"opening": "1"},
                    {"date_order": "custom"}, {"mapping": {"date": 2, "amount": 2}}, {"path": "/"}):
        body = {"request_id": str(uuid4()), "sources": [{"label": v.evidence_item.label, "version": v.number,
                                                         "options": options}]}
        assert client.post(BASE, body, format="json").status_code == 400
    _, items = start(client, v, other)
    request_id = str(items.first().job.request_id)
    items.filter(version=other).delete()
    replay = {"request_id": request_id, "sources": [
        {"label": x.evidence_item.label, "version": x.number} for x in (v, other)
    ]}
    assert client.post(BASE, replay, format="json").status_code == 400
    items.update(source_hash="0"*64)
    execute(items.get().pk)
    assert items.get().state == "failed"


@pytest.mark.parametrize("raw,order,expected", [
    ("03/04/2026", "iso", ""), ("03/04/2026", "dmy", "2026-04-03"), ("03/04/2026", "mdy", "2026-03-04"),
    ("2026.04.03", "ymd", "2026-04-03"), ("2026-02-29", "iso", ""), ("03/04/26", "mdy", ""),
])
def test_date_order(raw, order, expected):
    assert parse_date(raw, order) == expected


@pytest.mark.parametrize("raw,expected", [
    ("(1,234.5000)", "-1234.5000"), ("1,00.0", ""), ("$5", "5"), ("1E+3", ""), ("1,234.56789", ""),
])
def test_decimal_spelling(raw, expected):
    assert parse_money(raw, signed=True) == expected


def test_request_sources_filter_and_final_decision(user, client):
    first = ingest(user, CSV, "one.csv")
    other = ingest(user, CSV, "two.csv")
    for version in (first, other):
        process(version)
    url, items = start(client, first, other)
    for item in items:
        execute(item.pk)
    assert client.get(BASE).json()[0]["count"] == 2
    assert client.get(url).json()["needs_review"] is True
    rows = client.get(url+"/results", {"source": items.first().pk}).json()["rows"]
    assert len(rows) == 1 and rows[0]["label"] == first.evidence_item.label
    route = f"{url}/results/{rows[0]['id']}/review"
    for _ in range(2):
        assert client.post(route, {"action": "needs_sources"}, format="json").json()["status"] == "needs_sources"
    assert not TransactionDecision.objects.exists()
    assert len(client.get(url+"/results?status=pending").json()["rows"]) == 2
    assert len(client.get(url+"/results?status=proposed").json()["rows"]) == 1
    assert len(client.get(url+"/results?status=needs_sources").json()["rows"]) == 1
    assert client.post(route, {"action": "reject"}, format="json").status_code == 200
    assert [s["review"] for s in client.get(url).json()["sources"]] == [
        {"total": 1, "reviewed": 1}, {"total": 1, "reviewed": 0},
    ]
    remaining = client.get(url+"/results?status=pending").json()["rows"]
    assert [r["label"] for r in remaining] == [other.evidence_item.label]
    assert not client.get(url+"/results", {"source": items.first().pk, "status": "pending"}).json()["rows"]
    assert client.post(route, {"action": "needs_sources"}, format="json").status_code == 409
    assert not client.get(url+"/results?status=needs_sources").json()["rows"]


def test_email_attachment_and_copy_are_independent(user, client):
    from email.message import EmailMessage

    from caseorg_core.documents.models import DocumentVersion, FamilyLink
    from caseorg_core.extraction.reuse import copy_text

    email = EmailMessage()
    email["From"] = "sender@example.invalid"
    email["To"] = "desk@example.invalid"
    email["Subject"] = "Monthly statement"
    email.set_content("Synthetic correspondence with a statement.")
    email.add_attachment(CSV, maintype="text", subtype="csv", filename="enclosed.csv")
    parent = ingest(user, email.as_bytes(), "with-attachment.eml")
    process(parent)
    source = FamilyLink.objects.get(parent_version=parent).child_version
    assert source.kind == DocumentVersion.Kind.CSV
    run = process(source)
    url, items = start(client, source)
    execute(items.get().pk)
    row = client.get(url+"/results").json()["rows"][0]
    assert client.post(f"{url}/results/{row['id']}/review", {"action": "reject"}, format="json").status_code == 200
    copy = ingest(user, CSV, "same-data.csv")
    assert copy.pk != source.pk and copy_text(source, copy)
    new = copy.extraction_runs.order_by("-generation").first()
    assert new.blocks.last().geometry == run.blocks.last().geometry
    assert new.blocks.last().pk != run.blocks.last().pk
    second, items = start(client, copy)
    execute(items.get().pk)
    record = client.get(second+"/results").json()["rows"][0]
    assert record["status"] == "proposed" and record["anchor"] is None


def test_missing_periods_require_explicit_permitted_coverage(user, client):
    from caseorg_core.documents.models import UseGrant

    versions = [ingest(user, CSV, f"period-{i}.csv") for i in range(3)]
    urls = []
    for i, version in enumerate(versions):
        process(version)
        month = ("01", "03", "02")[i]
        url, _, _ = configured(client, version, {
            "currency": "CAD", "account_ref": "001", "period_start": f"2024-{month}-01",
            "period_end": f"2024-{month}-" + ("29" if month == "02" else "31"),
        })
        urls.append(url)
        gaps = client.get(urls[0]).json()["sources"][0]["missing_periods"]
        assert gaps == ([{"start": "2024-02-01", "end": "2024-02-29"}] if i == 1 else [])
    # A corrected period belongs to one account even when the old run is still accessible.
    period = {"currency": "CAD", "period_start": "2024-02-01", "period_end": "2024-02-29"}
    configured(client, versions[2], {**period, "account_ref": "002"})
    assert client.get(urls[0]).json()["sources"][0]["missing_periods"] == [
        {"start": "2024-02-01", "end": "2024-02-29"}
    ]
    configured(client, versions[2], {**period, "account_ref": "001"})
    assert not client.get(urls[0]).json()["sources"][0]["missing_periods"]
    UseGrant.objects.filter(acquisition__evidence_item=versions[2].evidence_item).update(status="revoked")
    assert len(client.get(urls[0]).json()["sources"][0]["missing_periods"]) == 1
    assert len(client.get(BASE).json()) == 2


@pytest.mark.django_db(transaction=True)
def test_two_workers_and_simultaneous_decisions(user, client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections
    from rest_framework.test import APIClient

    version = ingest(user, CSV, "parallel.csv")
    process(version)
    url, items = start(client, version)
    pk = items.get().pk
    barrier = Barrier(2, timeout=15)

    def thread(task):
        try:
            barrier.wait()
            return task()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(thread, [lambda: execute(pk)] * 2))
        assert items.get().rows.count() == 1
        row = client.get(url+"/results").json()["rows"][0]
        route = f"{url}/results/{row['id']}/review"

        def decide():
            c = APIClient()
            c.force_authenticate(user)
            return c.post(route, {"action": "accept", "values": row["values"]}, format="json").status_code

        assert sorted(pool.map(thread, [decide, decide])) == [200, 409]
    assert TransactionDecision.objects.count() == 1


def test_pdf_review_opens_original_generation_after_reprocessing(user, client):
    from caseorg_core.extraction.models import ExtractionRun, Rendition
    from caseorg_core.extraction.tests import base

    data = statement_pdf()
    version = ingest(user, data, "pinned.pdf")
    run = process(version)
    url, items = start(client, version)
    execute(items.get().pk)
    row = client.get(url + "/results").json()["rows"][0]
    route = f"{url}/results/{row['id']}/review"
    accepted = client.post(route, {"action": "accept", "values": {**row["values"], "currency": "CAD"}}, format="json")
    pin = accepted.json()["anchor"]
    # Simulate a newer OCR rendition with different bytes. The original review must still open its own PDF.
    alternate = statement_pdf(ruled=False)
    other = ingest(user, alternate, "alternate.pdf")
    rendition = Rendition.objects.create(source_version=version, blob=other.blob, kind=Rendition.Kind.OCR_PDF,
                                         pipeline_version="fixture")
    ExtractionRun.objects.create(version=version, status="ready", generation=2, profile="fixture", rendition=rendition)
    text = client.get(f"{base(version)}/text", {"page": 1, "anchor": pin}).json()
    assert text["historical"] and text["run"]["id"] == run.pk
    assert text["blocks"][0]["id"] == row["block"]
    for params, expected in [({"copy": "reading", "anchor": pin}, data), ({"copy": "reading"}, alternate)]:
        response = client.get(f"{base(version)}/file", params)
        assert b"".join(response.streaming_content) == expected
    for endpoint in ("file", "text"):
        assert client.get(f"{base(other)}/{endpoint}", {"copy": "reading", "anchor": pin}).status_code == 404


def test_worker_recovers_transient_io_but_stops_timed_out_parser(user, client, monkeypatch):
    from .services import document_jobs as jobs

    version = ingest(user, CSV, "recover.csv")
    process(version)
    url, items = start(client, version)
    pk = items.get().pk

    def fail(item, batch):
        raise OSError("private storage details")

    def timeout(item, batch):
        raise TimeoutError("private file name")

    with monkeypatch.context() as worker:
        worker.setattr(jobs, "rows_for", fail)
        for state in ("queued", "queued", "failed"):
            execute(pk)
            assert items.get().state == state
        assert "private" not in items.get().reason
        client.post(url+"/retry")
        worker.setattr(jobs, "rows_for", timeout)
        execute(pk)
        assert items.get().reason == "Table processing timed out"
        assert not items.get().rows.exists()
    client.post(url+"/retry")
    execute(pk)
    assert items.get().state == "completed"
