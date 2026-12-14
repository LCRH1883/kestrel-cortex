"""Name and date candidates found by a document job (M3, dictionary only). Invented names and documents only."""

import io
from uuid import uuid4

import pytest

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import (NameRejection, Party, PartyIdentifier, PartyMerge, Proceeding,
                                       ProceedingParty)
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction import fixtures
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401

from .document_models import DocumentJobItem, DocumentRow, TransactionDecision
from .mention_models import MentionRow
from .services import document_jobs as jobs
from .services import mention_scan
from .test_document_jobs import BASE, CSV

NOTES = ("Kim said Alex Kim and Jordan Kim met on 03/04/2025.\n\n"
         "박서연에게 2025년 3월 4일에 연락했다.\n\n"
         "Jordan Kim replied on 4 March 2025.\n").encode()


def member(name, short="", code="C1"):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON, short_name=short)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code=code), party=party,
                                   role=ProceedingParty.Role.WITNESS)
    return party


@pytest.fixture
def people(user):
    return member("Alex Kim", "Kim"), member("Jordan Kim", "Kim"), member("박서연")


def scan(client, *versions, request_id=None, **extra):
    payload = {"request_id": str(request_id or uuid4()), "operation": "mentions",
               "sources": [{"label": v.evidence_item.label, "version": v.number} for v in versions], **extra}
    response = client.post(BASE, payload, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    return f"{BASE}/{pk}", DocumentJobItem.objects.filter(job_id=pk).order_by("id")


def finish(items):
    for _ in range(50):
        pending = [i.pk for i in items.all() if i.state in jobs.ACTIVE]
        if not pending:
            return
        for pk in pending:
            jobs.execute(pk)
    raise AssertionError("scan did not finish")


def found(item, kind="name"):
    return [(r.written, tuple(r.candidates)) for r in MentionRow.objects.filter(item=item, kind=kind).order_by("pk")]


def records():
    return [m.objects.count() for m in (Party, PartyIdentifier, ProceedingParty, PartyMerge, NameRejection, Anchor,
                                        TransactionDecision)]


def test_scan_offers_every_person_a_name_may_be_at_exact_offsets(user, client, people):
    alex, jordan, seoyeon = people
    version = ingest(user, NOTES, "meeting notes.md")
    process(version)
    before = records()
    url, items = scan(client, version)
    finish(items)
    item = items.get()
    assert item.state == "completed" and item.operation == "mentions" and item.rule == mention_scan.RULE
    assert found(item) == [("Kim", (alex.id, jordan.id)), ("Alex Kim", (alex.id,)), ("Jordan Kim", (jordan.id,)),
                           ("박서연", (seoyeon.id,)), ("Jordan Kim", (jordan.id,))]
    dates = {r.written: (r.readings, r.precision) for r in MentionRow.objects.filter(item=item, kind="date")}
    assert dates["03/04/2025"] == (["2025-03-04", "2025-04-03"], "day")  # both readings stay open
    assert dates["2025년 3월 4일"] == (["2025-03-04"], "day") and dates["4 March 2025"] == (["2025-03-04"], "day")
    for row in MentionRow.objects.filter(item=item).select_related("block"):
        assert row.block.run_id == item.run_id and row.block.text[row.start:row.end] == row.written
        assert row.locator == f"key:{row.block.block_key}" and len(row.fingerprint) == len(row.source_key) == 64
    assert records() == before, "a scan never writes people, names, rejections or decisions"
    status = client.get(url).json()
    source = status["sources"][0]
    assert status["state"] == "completed" and status["needs_review"] is True
    assert source["operation"] == "mentions" and source["options"] == {} and source["stale"] is False
    assert source["review"] == {"total": 8, "reviewed": 0, "names": 5, "dates": 3, "unread": 0}
    assert source["names_changed"] is False
    case_people.add_name_identifier(proceeding=Proceeding.objects.get(code="C1"), party_id=alex.id,
                                    kind=PartyIdentifier.Kind.ALIAS, value="AK", source="manual")
    assert client.get(url).json()["sources"][0]["names_changed"] is True
    events = AuditEvent.objects.filter(target_id=str(item.job_id))
    assert list(events.values_list("action", "detail")) == [("analysis.mentions_started", {"count": 1})]
    assert client.get(url.replace("C1", "C2")).status_code == 404


def test_a_rejection_applies_to_the_rest_of_a_running_scan(user, client, people, monkeypatch):
    alex, jordan, _ = people
    version = ingest(user, b"Kim one.\n\nKim two.\n\nKim three.\n", "three notes.md")
    process(version)
    monkeypatch.setattr(mention_scan, "SECTIONS", 1)
    url, items = scan(client, version)
    item = items.get()
    here = Proceeding.objects.get(code="C1")
    jobs.execute(item.pk)
    rejection = name_rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=user)
    # The names stay frozen for the run: someone recorded mid-scan is offered only by a new scan.
    sam = member("Sam Kim", "Kim")
    jobs.execute(item.pk)
    name_rejections.withdraw(rejection=rejection, user=user)
    jobs.execute(item.pk)
    finish(items)
    assert found(items.get()) == [("Kim", (alex.id, jordan.id)), ("Kim", (alex.id,)), ("Kim", (alex.id, jordan.id))]
    assert [sam.id, "Sam Kim"] not in items.get().mapping["terms"]
    assert client.get(url).json()["sources"][0]["names_changed"] is True
    later, _ = scan(client, version)
    assert [sam.id, "Sam Kim"] in DocumentJobItem.objects.filter(job_id=later.rsplit("/", 1)[1]).get().mapping["terms"]


def test_pages_are_read_where_a_reading_has_them(user, client, people):
    from fpdf import FPDF

    alex, jordan, _ = people
    doc = FPDF()
    doc.set_font("Helvetica", size=12)
    for line in ("Alex Kim met Jordan Kim on 2025-03-04.", "Kim wrote back."):
        doc.add_page()
        doc.cell(0, 10, text=line)
    pdf = ingest(user, bytes(doc.output()), "letters.pdf")
    word = ingest(user, fixtures.notice_docx(), "notice.docx")
    for v in (pdf, word):
        process(v)
    _, items = scan(client, pdf, word)
    finish(items)
    first, second = items.all()
    assert first.mapping["read"] == second.mapping["read"] == "pages"
    assert found(first) == [("Alex Kim", (alex.id,)), ("Jordan Kim", (jordan.id,)), ("Kim", (alex.id, jordan.id))]
    assert {r.locator for r in first.mentions.all()} == {"page:1", "page:2"}
    # The DOCX sections repeat its fixed pages. Only the pages, which anchors cite, are read.
    # The fixed page wraps the date across a line. The row keeps the text exactly as it is on the page.
    [(locator, written, readings)] = second.mentions.values_list("locator", "written", "readings")
    assert locator == "page:1" and written.split() == ["April", "18,", "2024"] and readings == ["2024-04-18"]
    for row in MentionRow.objects.filter(item__in=items.all()).select_related("block"):
        assert row.block.text[row.start:row.end] == row.written and row.block.block_type == "page"


def test_email_reads_its_fixed_pages_and_never_infers_a_sender(user, client, people):
    from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file

    _, jordan, _ = people
    raw = ("From: Alex Kim <alex@example.invalid>\r\nTo: Jordan Kim <jordan@example.invalid>\r\n"
           "Subject: Visit\r\nDate: Tue, 04 Mar 2025 10:00:00 +0000\r\nMessage-ID: <m3-scan-1@example.invalid>\r\n"
           "Content-Type: text/plain; charset=utf-8\r\n\r\nJordan Kim will call on 03/04/2025.\r\n").encode()
    out = import_mail_file(user=user, stream=io.BytesIO(raw), filename="visit.eml", request_id="m3-scan-0001",
                           options=MailOptions(proceeding=Proceeding.objects.get(code="C1"), synthetic=True))
    version = EvidenceItem.objects.get(label=out.label).versions.get()
    _, items = scan(client, version)
    finish(items)
    item = items.get()
    assert item.mapping["read"] == "pages" and not item.mentions.filter(kind="unread").exists()
    assert ("Jordan Kim", (jordan.id,)) in found(item)
    assert all(r.locator.startswith("page:") and r.segment == "" for r in item.mentions.all())


def test_text_that_cannot_be_read_or_anchored_is_listed_not_skipped(user, client, people):
    version = ingest(user, b"Alex Kim.\n", "short.md")
    process(version)
    _, items = scan(client, version)
    finish(items)
    item = items.get()
    keyless = SourceBlock(run=item.run, order=900, page=None, block_key="", text="Alex Kim wrote.")
    decomposed = SourceBlock(run=item.run, order=901, page=None, block_key="x9", text="Café with Alex Kim")
    quoted = SourceBlock(run=item.run, order=902, page=None, block_key="q1", text="Alex Kim",
                         geometry={"segment": "quote"})
    rows, mapping = mention_scan.rows_for(item, [keyless, decomposed, quoted])
    assert [(r.kind, r.locator, r.reason, r.written) for r in rows] == [
        ("unread", "order:900", "no_locator", ""), ("unread", "order:901", "not_nfc", ""),
        ("name", "key:q1", "", "Alex Kim")]
    assert rows[2].segment == "quote" and mapping["unread"] == {"no_locator": 1, "not_nfc": 1}
    assert mapping["terms"] == item.mapping["terms"]


def test_requests_are_checked_against_the_operation(user, client, people):
    notes = ingest(user, NOTES, "gate notes.md")
    sheet = ingest(user, CSV, "gate.csv")
    for v in (notes, sheet):
        process(v)
    request_id = uuid4()
    url, items = scan(client, notes, request_id=request_id)
    body = {"request_id": str(request_id), "operation": "mentions",
            "sources": [{"label": notes.evidence_item.label, "version": 1}]}
    assert client.post(BASE, body, format="json").json()["id"] == url.rsplit("/", 1)[1]
    assert client.post(BASE, {**body, "operation": "statements"}, format="json").status_code == 400
    refused = client.post(BASE, {**body, "request_id": str(uuid4()),
                                 "sources": [{"label": sheet.evidence_item.label, "version": 1}]}, format="json")
    assert refused.status_code == 400 and "names and dates" in refused.json()["detail"]
    with_options = {**body, "request_id": str(uuid4()),
                    "sources": [{"label": notes.evidence_item.label, "version": 1, "options": {"name": "x"}}]}
    assert client.post(BASE, with_options, format="json").status_code == 400
    statements = {**body, "request_id": str(uuid4()), "operation": "statements"}
    assert client.post(BASE, statements, format="json").status_code == 400  # Markdown holds no statement rows
    assert client.post(BASE, {**body, "operation": "people"}, format="json").status_code == 400
    assert [j["id"] for j in client.get(BASE, {"operation": "mentions"}).json()] == [url.rsplit("/", 1)[1]]
    assert client.get(BASE).json() == [] and client.get(BASE, {"operation": "x"}).status_code == 400
    assert client.get(f"{url}/layout/{items.get().pk}").status_code == 404


def test_scan_recovery_replay_and_permissions(user, client, people):
    version = ingest(user, NOTES, "replay notes.md")
    process(version)
    _, items = scan(client, version)
    finish(items)
    item = items.get()
    rows = set(item.mentions.values_list("fingerprint", "source_key"))
    jobs.execute(item.pk)  # a duplicate delivery after completion changes nothing
    assert set(item.mentions.values_list("fingerprint", "source_key")) == rows
    url, again = scan(client, version)
    finish(again)
    assert set(again.get().mentions.values_list("fingerprint", "source_key")) == rows  # same reading, same keys
    assert not DocumentRow.objects.filter(item__in=[item, again.get()]).exists()
    DocumentJobItem.objects.filter(pk=again.get().pk).update(rule="mentions-dictionary-v0")
    assert client.get(url).json()["sources"][0]["stale"] is True
    _, third = scan(client, version)
    DocumentJobItem.objects.filter(pk=third.get().pk).update(rule="statement-v3")
    jobs.execute(third.get().pk)
    assert (third.get().state, jobs.reason_code(third.get())) == ("failed", "source_changed")
    failed = AuditEvent.objects.get(target_id=str(third.get().job_id), action="analysis.mentions_failed")
    assert failed.detail["code"] == "source_changed" and "Kim" not in str(failed.detail)
    _, fourth = scan(client, version)
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=version.blob).update(status="revoked")
    jobs.execute(fourth.get().pk)
    assert fourth.get().state == "cancelled" and not fourth.get().mentions.exists()


def test_cancel_during_a_batch_discards_its_rows(user, client, people, monkeypatch):
    version = ingest(user, NOTES, "cancelled notes.md")
    process(version)
    url, items = scan(client, version)
    original = mention_scan.rows_for

    def cancel(item, batch):
        assert client.post(url + "/cancel").status_code == 200
        return original(item, batch)

    monkeypatch.setattr(mention_scan, "rows_for", cancel)
    jobs.execute(items.get().pk)
    assert items.get().state == "cancelled" and not items.get().mentions.exists()
    assert AuditEvent.objects.filter(target_id=url.rsplit("/", 1)[1], action="analysis.mentions_cancel").exists()


def three_kims(user, client, monkeypatch, name):
    version = ingest(user, b"Kim one.\n\nKim two.\n\nKim three.\n", name)
    process(version)
    monkeypatch.setattr(mention_scan, "SECTIONS", 1)
    url, items = scan(client, version)
    return version, url, items


def test_a_merge_during_a_scan_offers_only_the_kept_person(user, client, people, monkeypatch):
    from caseorg_core.cases import merge as merging

    alex, jordan, _ = people
    _, _, items = three_kims(user, client, monkeypatch, "merged notes.md")
    jobs.execute(items.get().pk)
    merging.merge(merged=jordan, kept=alex, user=user)
    finish(items)
    assert found(items.get()) == [("Kim", (alex.id, jordan.id)), ("Kim", (alex.id,)), ("Kim", (alex.id,))]
    assert [jordan.id, "Jordan Kim"] in items.get().mapping["terms"], "the frozen names keep their recorded ids"


def test_retry_resumes_at_the_checkpoint_and_logs_ids_only(user, client, people, monkeypatch):
    _, url, items = three_kims(user, client, monkeypatch, "retried notes.md")
    item = items.get()
    jobs.execute(item.pk)
    DocumentJobItem.objects.filter(pk=item.pk).update(state="failed", reason=jobs.REASONS["processing_failed"])
    assert client.post(url + "/retry").status_code == 200
    finish(items)
    assert items.get().state == "completed" and items.get().cursor == items.get().mentions.last().block.order
    assert [w for w, _ in found(items.get())] == ["Kim"] * 3
    events = AuditEvent.objects.filter(target_id=url.rsplit("/", 1)[1]).order_by("pk")
    assert list(events.values_list("action", flat=True)) == ["analysis.mentions_started", "analysis.mentions_retry"]
    assert all("Kim" not in str(e.detail) and "Kim" not in e.target_label for e in events)


def test_status_polling_cost_does_not_grow_with_sources(user, client, people):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    versions, counts = [], []
    for n in range(1, 7):
        versions.append(ingest(user, f"Alex Kim, note {n}.\n".encode(), f"note {n}.md"))
        process(versions[-1])
        if n not in (1, 3, 6):
            continue
        url, items = scan(client, *versions)
        finish(items)
        with CaptureQueriesContext(connection) as refresh:
            status = client.get(url).json()
        assert len(status["sources"]) == n and all(s["review"]["names"] == 1 for s in status["sources"])
        counts.append(len(refresh))
    assert max(counts) - min(counts) <= 3, counts


def test_statement_and_mention_jobs_on_one_version_stay_apart(user, client, people):
    from caseorg_core.extraction.fixtures import statement_pdf

    from .test_document_jobs import start

    version = ingest(user, statement_pdf(), "both.pdf")
    process(version)
    statements, statement_items = start(client, version)
    mentions, mention_items = scan(client, version)
    finish(statement_items)
    finish(mention_items)
    assert [j["id"] for j in client.get(BASE).json()] == [statements.rsplit("/", 1)[1]]
    assert [j["id"] for j in client.get(BASE, {"operation": "mentions"}).json()] == [mentions.rsplit("/", 1)[1]]
    source = client.get(statements).json()["sources"][0]
    assert source["operation"] == "statements" and source["stale"] is False and "names_changed" not in source
    assert source["review"]["total"] == len(client.get(statements + "/results").json()["rows"]) > 0
    assert client.get(mentions + "/results").json()["rows"] == []
    assert not statement_items.get().mentions.exists() and not mention_items.get().rows.exists()
    dates = mention_items.get().mentions.filter(kind="date").values_list("written", flat=True)
    assert set(dates) >= {"2025-02-10", "2025-02-14"}
