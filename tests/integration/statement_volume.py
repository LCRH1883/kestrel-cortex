"""Opt-in PostgreSQL and two-worker Q2 rehearsal. Run statement-recovery.sh --volume."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch
from uuid import uuid4

from statement_recovery import JOBS, SOURCE, session

WIDTH = 100
TOTAL = 500
INTERRUPTED = 75


def main():
    if (not __debug__ or os.environ.get("POSTGRES_HOST") != "db"
            or os.environ.get("POSTGRES_USER") != "statement_test" or os.environ.get("POSTGRES_DB") != SOURCE):
        raise RuntimeError("Run statement-recovery.sh --volume in an isolated development stack.")
    with tempfile.TemporaryDirectory(prefix="synthetic-volume-") as directory:
        env = dict(os.environ, DJANGO_SETTINGS_MODULE="config.settings", DJANGO_SECRET_KEY=secrets.token_urlsafe(),
                   DEMO_USERNAME="batch-reviewer", DEMO_PASSWORD=secrets.token_urlsafe(), DATA_DIR=directory,
                   VAULT_DIR=str(Path(directory) / "vault"), BACKUP_DIR=str(Path(directory) / "archives"))
        command = [sys.executable, "-u", __file__]
        subprocess.run([*command, "prepare"], env=env, check=True)
        lost = subprocess.run([*command, "interrupt"], env=env)
        assert lost.returncode == INTERRUPTED, lost.returncode
        subprocess.run([*command, "resume"], env=env, check=True)


def original(number):
    return (f"Date,Description,Debit,Credit,Currency\r\n"
            f"2026-02-01,Synthetic row {number:04d},,{number}.25,CAD\r\n").encode()


def submit(client, sources):
    from caseorg_legal.analysis.document_models import DocumentJobItem

    payload = {"request_id": str(uuid4()), "sources": sources}
    response = client.post(JOBS, payload, format="json")
    assert response.status_code == 202, response.status_code
    assert client.post(JOBS, payload, format="json").json() == response.json()
    job = response.json()["id"]
    assert DocumentJobItem.objects.filter(job_id=job).count() == WIDTH
    return job


def prepare(directory):
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection
    from caseorg_core.documents import moves, volumes
    from caseorg_core.extraction.tests import ingest, process
    from caseorg_legal.analysis.document_models import DocumentJob, DocumentJobItem
    from caseorg_legal.analysis.services import document_jobs as jobs

    assert not connection.introspection.table_names()
    call_command("migrate", interactive=False, verbosity=0)
    call_command("createcachetable", verbosity=0)
    call_command("seed_demo", "--no-files", verbosity=0)
    client = session()
    actor = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
    sources = []
    for n in range(1, TOTAL + 1):
        version = ingest(actor, original(n), f"batch-{n:04d}.csv")
        assert version.blob.sha256 == sha256(original(n)).hexdigest()
        sources.append({"label": version.evidence_item.label, "version": version.number})
        if n % WIDTH == 0:
            print("Imported", n)
    oversized = {"request_id": str(uuid4()), "sources": sources[:WIDTH + 1]}
    assert client.post(JOBS, oversized, format="json").status_code == 400
    groups = [sources[i:i + WIDTH] for i in range(0, TOTAL, WIDTH)]

    def first(job):
        return DocumentJobItem.objects.filter(job_id=job).select_related("version").order_by("pk").first()

    cancelled = submit(client, groups[0])
    done = first(cancelled)
    assert process(done.version).status == "ready"
    jobs.execute(done.pk)
    assert client.post(f"{JOBS}/{cancelled}/cancel").status_code == 200
    ids = [submit(client, group) for group in groups]
    assert DocumentJob.objects.count() == len(groups) + 1
    lost, offline, waiter = map(first, ids[1:4])
    assert process(lost.version).status == "ready"
    mount = directory / "drive"
    drive = volumes.add_volume("Synthetic", str(mount), user=actor)
    moves.move_blob(offline.version.blob, drive, actor=actor)
    mount.rename(directory / "disconnected")
    assert process(offline.version).failed_step == "volume_offline"
    jobs.execute(offline.pk)
    offline.refresh_from_db()
    assert jobs.can_retry(offline) and jobs.reason_code(offline) == "volume_offline"
    jobs.execute(waiter.pk)
    waiter.refresh_from_db()
    assert waiter.state == "waiting"
    return {"jobs": ids, "cancelled": cancelled, "lost": lost.pk, "offline": offline.pk,
            "numbers": {s["label"]: n for n, s in enumerate(sources, 1)}}


def drain():
    from django_q.conf import Conf
    from django_q.models import Failure, OrmQ
    from caseorg_legal.analysis.document_models import DocumentJobItem
    from caseorg_legal.analysis.services import document_jobs as jobs

    assert Conf.WORKERS == 2 and Conf.ORM == "default" and not Conf.SYNC
    started = monotonic()
    worker = subprocess.Popen([sys.executable, "manage.py", "qcluster"])
    try:
        while monotonic() - started < 1800:
            assert worker.poll() is None, worker.returncode
            if not OrmQ.objects.exists() and not DocumentJobItem.objects.filter(state__in=jobs.ACTIVE).exists():
                break
            sleep(1)
        else:
            raise TimeoutError("Synthetic queue did not drain within 30 minutes")
    finally:
        worker.terminate()
        worker.wait(timeout=60)
    assert not Failure.objects.exists()
    print(f"Two-worker ORM queue drained in {monotonic() - started:.1f}s")


def resume(directory, saved):
    from django.core.management import call_command
    from django.utils import timezone
    from caseorg_core.documents import volumes
    from caseorg_core.documents.models import StorageVolume
    from caseorg_core.extraction.models import ExtractionRun
    from caseorg_legal.analysis.document_models import DocumentJobItem, DocumentRow
    from caseorg_legal.analysis.services import document_jobs as jobs

    client = session()
    lost = DocumentJobItem.objects.get(pk=saved["lost"])
    assert lost.state == "running" and lost.lease and not lost.rows.exists()
    DocumentJobItem.objects.filter(pk=lost.pk).update(updated_at=timezone.now() - timedelta(minutes=19))
    jobs.reconcile()
    lost.refresh_from_db()
    assert lost.state == "queued" and not lost.lease
    (directory / "disconnected").rename(directory / "drive")
    volumes.refresh(StorageVolume.objects.get())
    for _ in range(2):
        assert client.post(f"{JOBS}/{saved['jobs'][2]}/retry").status_code == 200
    assert DocumentJobItem.objects.get(pk=saved["offline"]).version.extraction_runs.count() == 2
    drain()
    cancelled = DocumentJobItem.objects.filter(job_id=saved["cancelled"])
    assert cancelled.filter(state="cancelled").count() == WIDTH - 1
    assert DocumentRow.objects.filter(item__in=cancelled).count() == 1
    completed = DocumentJobItem.objects.filter(job_id__in=saved["jobs"], state="completed")
    assert completed.count() == DocumentRow.objects.filter(item__in=completed).count() == TOTAL
    assert ExtractionRun.objects.filter(status="ready").count() == TOTAL
    assert ExtractionRun.objects.count() == TOTAL + 1
    verify(client, saved)
    call_command("verify_vault", full_drives=True)
    print("PASS 500 distinct sources, amounts, decisions, exact citations and original hashes; "
          "99 cancellations, interrupted lease, offline retry, repeated delivery and case isolation.")


def verify(client, saved):
    from caseorg_core.citations.services import verify_anchor
    from caseorg_core.documents.vault import sha256_of
    from caseorg_legal.analysis.document_models import TransactionDecision

    seen = set()
    for job in saved["jobs"]:
        url = f"{JOBS}/{job}"
        state = client.get(url).json()
        assert state["state"] == "completed" and len(state["sources"]) == WIDTH
        assert state["needs_review"] and all(s["review"] == {"total": 1, "reviewed": 0} for s in state["sources"])
        assert client.get(url.replace("/C1/", "/C2/") + "/results").status_code == 404
        first = client.get(url + "/results").json()
        last = client.get(url + "/results", {"cursor": first["next"]}).json()
        assert len(first["rows"]) == len(last["rows"]) == 50 and not last["next"]
        for row in first["rows"] + last["rows"]:
            n = saved["numbers"][row["label"]]
            assert n not in seen
            seen.add(n)
            values = row["values"]
            assert (values["amount"], values["currency"], values["direction"]) == (f"{n}.25", "CAD", "credit")
            cell = row["cells"][values["column"]]
            assert cell["value"] == f"{n}.25"
            route = f"{url}/results/{row['id']}/review"
            payload = {"action": "accept", "values": values}
            response = client.post(route, payload, format="json")
            assert response.status_code == 200, response.status_code
            if n == 1:
                assert client.post(route, payload, format="json").status_code == 409
            decision = TransactionDecision.objects.select_related("anchor__version__blob__volume").get(
                anchor_id=response.json()["anchor"])
            anchor = decision.anchor
            assert anchor.quote == f"{n}.25" and verify_anchor(anchor)["status"] == "resolved"
            assert anchor.segments[0]["block_id"] == row["block"]
            blob = anchor.version.blob
            assert sha256_of(blob.path) == blob.sha256 == sha256(original(n)).hexdigest()
        state = client.get(url).json()
        assert not state["needs_review"] and all(s["review"] == {"total": 1, "reviewed": 1} for s in state["sources"])
        assert not client.get(url + "/results", {"status": "pending"}).json()["rows"]
        print("Verified", len(seen), "sources")
    assert len(seen) == TransactionDecision.objects.count() == TOTAL


def run(phase):
    import django
    django.setup()
    from django.conf import settings
    from django.db import connection
    from caseorg_legal.analysis.services import document_jobs as jobs

    directory = Path(os.environ["DATA_DIR"])
    assert __debug__ and directory.parent == Path("/tmp") and directory.name.startswith("synthetic-volume-")
    assert settings.VAULT_DIR == directory / "vault"
    assert connection.settings_dict["NAME"] == SOURCE and connection.settings_dict["USER"] == "statement_test"
    report = directory / "jobs.json"
    if phase == "prepare":
        report.write_text(json.dumps(prepare(directory)))
    else:
        saved = json.loads(report.read_text())
        if phase == "interrupt":
            # Exit the isolated claiming process without executing Python cleanup or publishing rows.
            with patch.object(jobs, "rows_for", side_effect=lambda *_: os._exit(INTERRUPTED)):
                jobs.execute(saved["lost"])
        elif phase == "resume":
            resume(directory, saved)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        run(sys.argv[1])
