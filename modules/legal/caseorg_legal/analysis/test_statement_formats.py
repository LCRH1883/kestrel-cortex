"""Vendor-style statements through the real import path, and the shareable format check over the same files."""

import json
import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction import format_report
from caseorg_core.extraction.fixtures import statement_xlsx
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .document_models import DocumentJobItem
from .services import document_jobs as jobs
from .services.statement_values import money_currency, parse_date, parse_money
from .test_document_layouts import configured
from .vendor_statement_samples import PDF_EXPECTED, SAMPLES, UNCLEAR, statement_pdf_text

URL = "/api/analysis/check-statement"


def ask(client, data, name="statement.csv"):
    response = client.post(URL, {"file": SimpleUploadedFile(name, data)}, format="multipart")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    return response.json()


def values(client, url):
    rows, cursor = [], 0
    while cursor is not None:
        page = client.get(f"{url}/results", {"cursor": cursor}).json()
        rows += [r["values"] for r in page["rows"]]
        cursor = page["next"]
    return [(v["date"], v["amount"], v["currency"], v["direction"]) for v in rows]


def test_vendor_layouts_are_at_least_98_percent_exact(user, client):
    right = total = 0
    wrong = {}
    for sample in SAMPLES:
        version = ingest(user, sample.data, f"{sample.name}.csv")
        assert process(version).status == "ready", sample.name
        url, _, _ = configured(client, version, sample.options)
        actual = values(client, url)
        total += len(sample.expected)
        good = sum(a == b for a, b in zip(actual, sample.expected))
        right += good
        if actual != sample.expected:
            wrong[sample.name] = actual
    assert not wrong
    assert right / total >= 0.98


def test_pdf_statement_text_with_month_names(user, client):
    version = ingest(user, statement_pdf_text(), "statement.pdf")
    assert process(version).status == "ready"
    url, _, _ = configured(client, version, {})
    assert values(client, url) == PDF_EXPECTED
    report = ask(client, statement_pdf_text(), "statement.pdf")
    assert (report["layout"], report["read"], report["problem"]) == ("pdf", 3, "")
    assert {r["reason"] for r in report["skipped_rows"]} == {"heading", "outside_table"}
    assert report["not_understood"] == [
        {"field": "currency", "reason": "not_stated", "count": 3, "places": report["not_understood"][0]["places"]}]


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_check_accounts_for_every_row(client, sample):
    report = ask(client, sample.data)
    if "mapping" in sample.options:
        assert report["problem"] == "no_headings" and report["read"] == 0
        assert report["skipped"] == len(sample.expected)
        return
    assert (report["read"], report["skipped"]) == (len(sample.expected), sample.skipped)
    assert report["total"] == report["read"] + report["skipped"]
    assert report["skipped"] == sum(r["count"] for r in report["skipped_rows"])
    wanted = sample.options.get("date_order", "")
    assert report["date_order"] == wanted
    assert not [n for n in report["not_understood"] if n["field"] in ("date", "amount")]


@pytest.mark.parametrize("name", UNCLEAR)
def test_check_says_what_was_not_understood(client, name):
    text, expected = UNCLEAR[name]
    report = ask(client, text.encode())
    assert {(n["field"], n["reason"], n["count"]) for n in report["not_understood"]} == expected
    assert report["not_understood"][0]["places"][0] == {"row": 2}


def _leaves(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def test_check_never_repeats_the_file(client):
    """Every word in the report comes from the fixed lists, and nothing from the file appears in it."""
    words = (format_report.UNITS | format_report.PROBLEMS | format_report.SKIPPED | format_report.FIELDS
             | format_report.REASONS | format_report.COLUMNS | format_report.NOTES | format_report.DATE_ORDERS
             | {"csv", "xlsx", "pdf"})
    files = [(s.data, "Quillfern 999901.csv") for s in SAMPLES]
    files += [(text.encode(), "Quillfern.csv") for text, _ in UNCLEAR.values()]
    files += [(statement_pdf_text(), "Quillfern.pdf"), (statement_xlsx(title="Quillfern"), "Quillfern.xlsx"),
              (b"Quillfern 987.60", "Quillfern.pdf"), (b'Date,Amount\n"Quillfern', "Quillfern.csv")]
    for data, name in files:
        report = ask(client, data, name)
        for leaf in _leaves(report):
            assert type(leaf) is int or leaf in words
        text = json.dumps(report, ensure_ascii=False)
        assert not re.search(r"quillfern|zebrawood|퀼펀|제브라우드|\d\.\d|\d{5}|\*\*|£|원", text, re.I)
        # Row numbers are small; no amount or account number can be hiding among the integers.
        assert max(n for n in _leaves(report) if type(n) is int) < 60


def test_report_refuses_words_that_are_not_on_the_lists():
    report = format_report.Report(["csv"])
    for attempt in (lambda: report.skip("Quillfern"), lambda: report.unclear("date", "03/04/2026"),
                    lambda: report.note("Quillfern"), lambda: report.skip("blank", {"row": "Quillfern"}),
                    lambda: report.skip("blank", {"name": 1}), lambda: report.build("Quillfern")):
        with pytest.raises(format_report.NotShareable) as caught:
            attempt()
        assert "Quillfern" not in str(caught.value)
    report.columns = ["Quillfern"]
    with pytest.raises(format_report.NotShareable):
        report.build()


def test_check_imports_and_stores_nothing(client):
    before = (DocumentVersion.objects.count(), DocumentJobItem.objects.count(), AuditEvent.objects.count())
    with CaptureQueriesContext(connection) as queries:
        ask(client, SAMPLES[0].data)
    assert not [q["sql"] for q in queries if re.match(r"\s*(INSERT|UPDATE|DELETE)", q["sql"], re.I)]
    assert before == (DocumentVersion.objects.count(), DocumentJobItem.objects.count(), AuditEvent.objects.count())


def test_hidden_blank_and_unreadable_files_are_reported(client):
    report = ask(client, statement_xlsx(), "book.xlsx")
    skipped = {r["reason"]: r for r in report["skipped_rows"]}
    assert skipped["hidden"]["places"] == [{"sheet": 1, "row": 4}] and "hidden_sheets" in report["notes"]
    assert ask(client, b"x", "old.xls")["problem"] == "old_excel"
    assert ask(client, b"hello", "notes.docx")["problem"] == "not_supported"
    assert client.post(URL, {}, format="multipart").status_code == 400
    assert APIClient().post(URL, {}, format="multipart").status_code == 403


def test_completed_rows_of_the_earlier_rule_stay_reviewable(user, client):
    version = ingest(user, b"Date,Description,Debit,Currency\n2026-03-02,Quillfern,12.40,CAD\n", "earlier.csv")
    process(version)
    url, item, _ = configured(client, version, {})
    DocumentJobItem.objects.filter(pk=item.pk).update(rule="statement-v3")
    assert client.get(url).json()["sources"][0]["stale"] is False
    row = client.get(f"{url}/results").json()["rows"][0]
    response = client.post(f"{url}/results/{row['id']}/review", {"action": "accept", "values": row["values"]},
                           format="json")
    assert response.status_code == 200, response.content
    item.refresh_from_db()
    item.state = "queued"
    assert jobs.rule_for(item) == jobs.RULE


@pytest.mark.parametrize("raw,amount,currency", [
    ("₩12,000", "12000", "KRW"), ("12,000원", "12000", "KRW"), ("-$5.10", "5.10", ""), ("$-5.10", "5.10", ""),
    ("−5.10", "5.10", ""), ("5.10-", "5.10", ""), ("(£5.10)", "5.10", "GBP"), ("CA$5", "5", "CAD"),
    ("USD 5.10", "5.10", "USD"), ("5.10 CR", "5.10", ""), ("-(5.10)", "", ""), ("5,10", "", ""),
    ("1.234,56", "", ""), ("(5.10", "", ""), ("$5 USD", "", ""),
])
def test_amount_spellings(raw, amount, currency):
    assert (parse_money(raw), money_currency(raw)) == (amount, currency)


@pytest.mark.parametrize("raw,expected", [
    ("2026.03.02 14:05:11", "2026-03-02"), ("2026/3/2", "2026-03-02"), ("20260302", "2026-03-02"),
    ("02032026", ""), ("2026년 3월 2일", "2026-03-02"), ("2-Mar-2026", "2026-03-02"), ("Mar 2, 2026", "2026-03-02"),
    ("02 Mar 26", ""), ("31 Feb 2026", ""), ("02/03/2026", ""), ("2026-03-02T23:30:00Z", ""),
])
def test_date_spellings(raw, expected):
    assert parse_date(raw, "iso") == expected
