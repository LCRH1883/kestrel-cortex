"""Check fixed, independently labelled values, locations and search links across synthetic sources."""

import csv
import io
from email.message import EmailMessage
from hashlib import sha256

import pytest

from caseorg_core.ai.services.embeddings import hybrid_retrieve
from caseorg_core.documents.models import UseGrant
from caseorg_core.documents.vault import sha256_of
from caseorg_core.extraction.fixtures import bilingual_ledger_pdf, statement_xlsx
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401 (fixtures)
from caseorg_core.search.service import search

from .services.document_jobs import execute
from .test_document_jobs import start


def test_twenty_csv_layouts_keep_currency_direction_and_exact_amount(user, client):
    # Five rotations, both debit/credit orders, and two independent sets of header labels.
    versions = []
    expected = {}
    for headings in [("Date", "Description", "Debit", "Credit", "Currency"),
                     ("거래일자", "적요", "출금", "입금", "통화")]:
        for order in [(0, 1, 2, 3, 4), (4, 3, 2, 1, 0)]:
            for offset in range(5):
                columns = order[offset:] + order[:offset]
                output = io.StringIO(newline="")
                writer = csv.writer(output)
                writer.writerow([headings[j] for j in columns])
                labels = []
                for day in range(1, 11):
                    amount = f"{1000 + day}.{day:02}"
                    quote = f"1,{day:03}.{day:02}"
                    currency = ("CAD", "USD", "KRW")[day % 3]
                    record = [f"2026-04-{day:02}", f"Order, {day}", quote if day % 2 else "",
                              "" if day % 2 else quote, currency]
                    writer.writerow([record[j] for j in columns])
                    labels.append((amount, currency, "debit" if day % 2 else "credit", quote))
                version = ingest(user, output.getvalue().encode("utf-8-sig"), f"layout-{len(versions)}.csv")
                assert process(version).status == "ready"
                versions.append(version)
                expected[version.evidence_item.label] = labels
    url, items = start(client, *versions)
    for item in items:
        execute(item.pk)
    actual = {label: [] for label in expected}
    cursor = 0
    while True:
        page = client.get(url + "/results", {"cursor": cursor}).json()
        for row in page["rows"]:
            values = row["values"]
            cell = row["cells"][values["column"]]
            actual[row["label"]].append((values["amount"], values["currency"], values["direction"], cell["value"]))
        cursor = page["next"]
        if not cursor:
            break
    assert actual == expected


def test_bilingual_holdout_preserves_repeated_quotes_and_reference_links(user, client):
    ledger = ingest(user, bilingual_ledger_pdf(), "ledger.pdf")
    # The matching reference is known to the fixture. A similar amount alone is not a link.
    receipt = ingest(user, (
        'Date,Description,Credit,Debit,Currency\r\n'
        '2026-02-10,"NQ Workshop 😀\r\nNQX127",,74.50,CAD\r\n'
        '2026-02-12,Unrelated,,74.50,CAD\r\n'
    ).encode("utf-8-sig"), "receipts.csv")
    for version in (ledger, receipt):
        assert process(version).status == "ready"
    url, items = start(client, ledger, receipt)
    for item in items:
        execute(item.pk)
    assert client.get(url).json()["state"] == "completed"
    rows = client.get(url + "/results").json()["rows"]
    expected = [
        (1, "2026-02-10", "Northquay NQX127", "debit", "74.50", 2, "74.50"),
        (1, "2026-02-11", "NQ adjustment", "credit", "74.50", 3, "74.50"),
        (2, "2026-02-12", "환급", "credit", "74.50", 2, "74.50"),
        (2, "2026-02-13", "설치", "debit", "1230.07", 3, "1,230.07"),
        (None, "2026-02-10", "NQ Workshop 😀\r\nNQX127", "debit", "74.50", 3, "74.50"),
        (None, "2026-02-12", "Unrelated", "debit", "74.50", 3, "74.50"),
    ]
    assert len(rows) == len(expected)
    locations = set()
    for row, (page, date, memo, direction, amount, column, quote) in zip(rows, expected, strict=True):
        values = row["values"]
        assert (row["page"], values["date"], values["description"], values["direction"],
                values["amount"], values["column"]) == (page, date, memo, direction, amount, column)
        assert values["currency"] == "CAD"
        cell = row["cells"][column]
        block = client.get(f"/api/proceedings/C1/blocks/{row['block']}").json()
        assert block["text"][cell["start"]:cell["end"]] == cell["value"] == quote
        locations.add((row["block"], cell["start"], cell["end"]))
    assert len(locations) == len(expected)
    assert rows[4]["locator"] == "s1:r2" and rows[5]["locator"] == "s1:r3"
    for version in (ledger, receipt):
        assert sha256_of(version.blob.path) == version.blob.sha256
    case = items.first().job.proceeding
    for visible in (True, False):
        if not visible:
            UseGrant.objects.filter(acquisition__evidence_item=receipt.evidence_item).update(status="revoked")
            assert client.get(url + "/results").status_code == 404
        expected_ids = {rows[0]["block"], rows[4]["block"]} if visible else {rows[0]["block"]}
        hits = search(user, case, "NQX127", kinds=["evidence_passage"])["results"]
        assert {h["locator"]["block_id"] for h in hits} == expected_ids
        matches = hybrid_retrieve(user, case, "NQX127")
        assert {h["block_id"] for h in matches if "NQX127" in h["quote"]} == expected_ids


@pytest.mark.parametrize("named", [True, False])
def test_attached_statements_keep_separate_sources_grants_and_citations(user, client, named):
    mail = EmailMessage()
    mail["From"] = "report@example.invalid"
    mail["To"] = "filing@example.invalid"
    mail["Subject"] = "Two statements for inspection"
    mail["Message-ID"] = "<review-mail-01@example.invalid>"
    mail.set_content("See the two attached statements.")
    csv = b'Date,Description,Debit,Currency\r\n2026-01-21,"AttachmentMatch\nTaxi",10.25,CAD\r\n'
    book = statement_xlsx()
    mail.add_attachment(csv, maintype="text" if named else "application", subtype="csv",
                        disposition="attachment", filename="receipts.csv" if named else None)
    mail.add_attachment(book, maintype="application", disposition="attachment", filename="거래.xlsx" if named else None,
                        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    original = mail.as_bytes()
    parent = ingest(user, original, "statements.eml")
    assert process(parent).status == "ready"
    links = list(parent.family_children.select_related("child_version__blob").order_by("locator"))
    assert len(links) == 2
    if named:
        assert [link.filename for link in links] == ["receipts.csv", "거래.xlsx"]
    else:
        assert links[0].filename.endswith(".csv") and links[1].filename.endswith(".xlsx")
    receipt, ledger = (link.child_version for link in links)
    assert (receipt.kind, ledger.kind) == ("csv", "xlsx")
    assert receipt.evidence_item_id != ledger.evidence_item_id
    assert process(receipt).status == process(ledger).status == "ready"
    url, items = start(client, receipt, ledger)
    for item in items:
        execute(item.pk)
    rows = client.get(url + "/results").json()["rows"]
    assert len(rows) == 3 and "Excluded row" not in str(rows)
    for version in (receipt, ledger):
        row, = [r for r in rows if r["label"] == version.evidence_item.label and r["locator"] == "s1:r2"]
        assert row["values"]["amount"] == "10.25"
        response = client.post(f"{url}/results/{row['id']}/review", {
            "action": "accept", "values": row["values"],
        }, format="json")
        assert response.status_code == 200, response.content
    history = "/api/proceedings/C1/intelligence/transactions"
    before = client.get(history).json()
    assert {(r["source"], r["position"]) for r in before["rows"]} == {
        (receipt.evidence_item.label, "CSV!C2 (lines 2–3)"), (ledger.evidence_item.label, "거래!C2"),
    }
    assert len({r["anchor"] for r in before["rows"]}) == 2
    anchor = next(r["anchor"] for r in before["rows"] if r["source"] == receipt.evidence_item.label)
    anchor_url = f"/api/proceedings/C1/anchors/{anchor}"
    assert client.get(anchor_url).json()["alignment"]["status"] == "resolved"
    case = items.first().job.proceeding

    def hits():
        return search(user, case, "AttachmentMatch", kinds=["evidence_passage"])["results"]

    expected = next(r["block"] for r in rows if r["label"] == receipt.evidence_item.label)
    assert [r["locator"]["block_id"] for r in hits()] == [expected]
    links[0].child_acquisition.grants.update(status="revoked")
    assert client.get(anchor_url).status_code == 404 and not hits()
    assert client.get(url + "/results").status_code == 404
    assert client.post(history + "/csv", {"preview": before["preview"]}, format="json").status_code == 409
    remaining, = client.get(history).json()["rows"]
    assert remaining["source"] == ledger.evidence_item.label
    for version, payload in ((parent, original), (receipt, csv), (ledger, book)):
        assert sha256_of(version.blob.path) == version.blob.sha256 == sha256(payload).hexdigest()
