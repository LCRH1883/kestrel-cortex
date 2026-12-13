"""Exercise real pg_dump and pg_restore with separate, newly created databases. See statement-recovery.sh."""

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from uuid import uuid4

SOURCE = "test_statements_source"
RESTORED = "test_statements_restored"
BASE = "/api/proceedings/C1"
JOBS = BASE + "/intelligence/jobs"
LIST = BASE + "/intelligence/transactions"


def main():
    if (not __debug__ or os.environ.get("POSTGRES_HOST") != "db"
            or os.environ.get("POSTGRES_USER") != "statement_test" or os.environ.get("POSTGRES_DB") != SOURCE):
        raise RuntimeError("Run tests/integration/statement-recovery.sh in a disposable development stack.")
    with tempfile.TemporaryDirectory(prefix="statement recovery ") as directory:
        env = dict(os.environ, DJANGO_SECRET_KEY=secrets.token_urlsafe(), DEMO_USERNAME="synthetic",
                   DEMO_PASSWORD=secrets.token_urlsafe(), BACKUP_DIR=str(Path(directory) / "archives"))
        for db in (SOURCE, RESTORED):
            vault = Path(directory) / db
            subprocess.run([sys.executable, __file__, directory], check=True,
                           env=dict(env, POSTGRES_DB=db, VAULT_DIR=str(vault)))


def session():
    from rest_framework.test import APIClient
    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username=os.environ["DEMO_USERNAME"], password=os.environ["DEMO_PASSWORD"])
    return client


def analyze(client, sources):
    from caseorg_legal.analysis.document_models import DocumentJobItem
    from caseorg_legal.analysis.services import document_jobs
    payload = {"request_id": str(uuid4()), "sources": sources}
    response = client.post(JOBS, payload, format="json")
    assert response.status_code == 202, response.content
    job = response.json()["id"]
    for item in DocumentJobItem.objects.filter(job_id=job).order_by("pk"):
        document_jobs.execute(item.pk)
    url = f"{JOBS}/{job}"
    assert client.get(url).json()["state"] == "completed"
    return url, client.get(url + "/results").json()["rows"]


def queue_visibility(client, path, include):
    body = {"include": include}
    sample = client.post(path, body, format="json")
    assert sample.status_code == 200 and "Excluded row" not in str(sample.content)
    body.update(preview=sample.json()["preview"], confirmed=True)
    response = client.post(path, body, format="json")
    assert response.status_code == 202, response.content
    return response.json()["generation"]


def prepare(client):
    from django.contrib.auth import get_user_model
    from caseorg_core.extraction.fixtures import statement_pdf, statement_xlsx
    from caseorg_core.extraction.jobs import queue_extraction
    from caseorg_core.extraction.tests import ingest, process

    actor = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
    csv_bytes = b'Date,Description,Debit,Credit,Currency\r\n2025-01-12,"Item,\nsecond line",,10.25,CAD\r\n'
    versions = [ingest(actor, data, name) for data, name in (
        (statement_pdf(), "sample.pdf"), (statement_xlsx(), "sample.xlsx"), (csv_bytes, "sample.csv"))]
    sources = []
    for v in versions:
        assert process(v).status == "ready"
        sources.append({"label": v.evidence_item.label, "version": v.number})
    sources[-1]["options"] = {"name": "Journal", "currency": "CAD", "account_ref": "0007",
                              "opening": "0", "closing": "10.25", "convention": "credit_increases"}
    url, rows = analyze(client, sources)
    assert len(rows) == 7
    for row, action in zip(rows, ("accept", "reject", "needs_sources", "", "accept", "", "accept"), strict=True):
        if action:
            body = {"action": action}
            if action == "accept":
                body["values"] = {**row["values"], "currency": "CAD"}
            response = client.post(f"{url}/results/{row['id']}/review", body, format="json")
            assert response.status_code == 200, response.content

    # Keep the approved CSV citation pinned to a reading that is no longer current.
    queue_extraction(versions[-1])
    assert process(versions[-1]).generation == 2
    # Leave a waiting job so recovery also has to preserve its pinned selection.
    waiting = ingest(actor, csv_bytes + b"2025-01-14,Extra,1,,CAD\r\n", "waiting.csv")
    pending = {"label": waiting.evidence_item.label, "version": waiting.number}
    from caseorg_legal.analysis.services import document_jobs
    from caseorg_core.cases.models import Proceeding
    job = document_jobs.start(actor, Proceeding.objects.get(code="C1"), uuid4(), [pending])
    document_jobs.execute(job.items.get().pk)
    assert job.items.get().state == "waiting"
    book = sources[1]
    path = f"{BASE}/evidence/{book['label']}/versions/{book['version']}"
    assert queue_visibility(client, path + "/workbook", ["rows"]) == 2
    return {"url": url, "sources": sources, "pending": str(job.pk), "book": path}


def snapshot(client, case):
    from caseorg_core.audit import actions
    from caseorg_core.audit.models import AuditEvent
    from caseorg_core.extraction.models import WorkbookReview
    from caseorg_core.sync.identity import uuid_for
    from caseorg_legal.analysis.document_models import TransactionDecision
    job = client.get(case["url"]).json()
    rows = client.get(case["url"] + "/results").json()["rows"]
    assert [r["status"] for r in rows].count("needs_sources") == 1
    source = job["sources"][-1]
    assert source["stale"] and source["balance"]["status"] == "balanced"
    preview = client.get(f"{case['url']}/layout/{source['id']}").json()
    assert preview["templates"][0]["name"] == "Journal"
    assert "account_ref" not in preview["templates"][0]
    history = client.get(LIST).json()
    assert history["count"] == 3
    assert client.get(LIST.replace("/C1/", "/C2/")).json()["count"] == 0
    for row in history["rows"]:
        assert row["reviewer"] == os.environ["DEMO_USERNAME"]
        anchor = client.get(f"{BASE}/anchors/{row['anchor']}").json()
        assert anchor["alignment"]["status"] == "resolved"
        assert row["generation"] == 1
        assert hashlib.sha256(row["quote"].encode()).hexdigest() == row["quote_hash"]
    csv_response = client.post(LIST + "/csv", {"preview": history["preview"]}, format="json")
    assert csv_response.status_code == 200
    entries = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"), newline="")))
    assert {e["position"] for e in entries} == {"CSV!D2 (lines 2–3)", "거래!C2", "PDF p. 1"}
    decisions = list(TransactionDecision.objects.select_related("anchor__run").order_by("pk"))
    assert len(decisions) == 4
    ids = [[str(uuid_for(obj)) for obj in (d, d.anchor, d.anchor.run)] for d in decisions]
    assert all(u != "None" for group in ids for u in group)
    reviews = list(AuditEvent.objects.filter(action__in=["analysis.documents_accept", "analysis.documents_reject"])
                   .order_by("pk").values_list("pk", flat=True))
    assert len(reviews) == 4
    approval = WorkbookReview.objects.select_related("run__version__blob").get()
    reading = client.get(case["book"] + "/reader").json()
    assert reading["run"]["generation"] == 1 and reading["latest_run"]["status"] == "pending"
    assert approval.run.status == "pending" and approval.run.generation == 2 and approval.include == ["rows"]
    assert approval.source_hash == approval.run.version.blob.sha256 == reading["sha256"]
    assert "Excluded row" not in str(reading)
    event = AuditEvent.objects.get(action=actions.WORKBOOK_REVIEWED)
    book = [event.pk, approval.actor_id, approval.proceeding_id, approval.run_id, approval.source_hash]
    return {"job": job, "rows": rows, "preview": preview, "ids": ids, "reviews": reviews,
            "list": history["rows"], "totals": history["totals"], "csv": entries, "book": book}


def check_restored_workbook(client, path):
    from caseorg_core.extraction.models import WorkbookReview
    from caseorg_core.extraction.tests import process

    version = WorkbookReview.objects.get().run.version
    assert process(version).status == "ready"
    assert not WorkbookReview.objects.exists()
    shown = client.get(path + "/reader").json()
    assert shown["run"]["details"]["included_hidden"] == ["rows"]
    assert "Excluded row" in str(shown["blocks"]) and "Excluded column" not in str(shown["blocks"])
    assert queue_visibility(client, path + "/workbook", []) == 3
    assert process(version).status == "ready"
    reset = client.get(path + "/reader").json()
    assert reset["sha256"] == shown["sha256"] and "Excluded row" not in str(reset["blocks"])
    assert not WorkbookReview.objects.exists()


def check_replay(client, case):
    from caseorg_core.documents.models import UseGrant
    from caseorg_core.extraction.tests import process
    from caseorg_legal.analysis.document_models import DocumentJobItem, TransactionDecision
    from caseorg_legal.analysis.services import document_jobs
    item = DocumentJobItem.objects.get(job_id=case["pending"])
    assert item.state == "waiting"
    assert process(item.version).status == "ready"
    item.refresh_from_db()
    assert item.state == "queued"
    document_jobs.execute(item.pk)
    assert item.rows.count() == 2
    _, rows = analyze(client, case["sources"])
    assert [r["status"] for r in rows].count("accepted") == 3
    assert [r["status"] for r in rows].count("rejected") == 1
    assert TransactionDecision.objects.count() == 4
    old = client.get(LIST).json()["preview"]
    UseGrant.objects.filter(proceeding__code="C1",
                            acquisition__evidence_item__label=case["sources"][0]["label"]).update(status="revoked")
    assert client.get(LIST).json()["count"] == 2
    assert client.post(LIST + "/csv", {"preview": old}, format="json").status_code == 409


def run(directory):
    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connection
    from caseorg_core.platform import backups

    db = connection.settings_dict["NAME"]
    assert db in (SOURCE, RESTORED) and settings.VAULT_DIR == directory / db
    assert connection.settings_dict["USER"] == "statement_test" and not connection.introspection.table_names()
    report = directory / "expected.json"
    if db == SOURCE:
        print("Creating clean synthetic database, readings, decisions and a waiting job.")
        call_command("migrate", interactive=False, verbosity=0)
        call_command("createcachetable", verbosity=0)
        call_command("seed_demo", "--no-files", verbosity=0)
        client = session()
        case = prepare(client)
        expected = snapshot(client, case)
        call_command("verify_vault")
        call_command("backup")
        report.write_text(json.dumps({"case": case, "snapshot": expected}), encoding="utf8")
    else:
        saved = json.loads(report.read_text(encoding="utf8"))
        archive, = settings.BACKUP_DIR.glob("*.tar.gz")
        dry = backups.restore_backup(archive)
        assert dry["verified"] and not dry["restored"] and dry["target_tables"] == dry["target_vault_files"] == 0
        call_command("restore", str(archive), yes=True)
        call_command("verify_vault")
        client = session()
        actual = snapshot(client, saved["case"])
        expected = saved["snapshot"]
        assert actual == expected, sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        check_replay(client, saved["case"])
        check_restored_workbook(client, saved["case"]["book"])
        call_command("verify_vault")
        print("PASS restored exact citations, decisions, UUIDs, layout, audit and private CSV. "
              "Waiting work resumed, replay preserved decisions and revocation blocked the old preview. "
              "A pending workbook approval was applied once and visible cells were restored.")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        run(Path(sys.argv[1]))
