"""Synthetic failure, restart and retry scenarios across extraction and statement review."""

from datetime import timedelta

import pytest
from django.utils import timezone

from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.extraction import jobs as extraction
from caseorg_core.extraction.fixtures import statement_pdf
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401 (fixtures)

from .document_models import TransactionDecision
from .services import document_jobs as jobs
from .test_document_jobs import CSV, start


def test_shared_read_failure_wakes_both_waiters_and_retry_creates_one_reading(
    user, client, monkeypatch, django_capture_on_commit_callbacks,
):
    version = ingest(user, CSV, "drive.csv")
    reading = version.extraction_runs.get()
    first, second = start(client, version), start(client, version)
    for url, items in (first, second):
        jobs.execute(items.get().pk)
        source, = client.post(url + "/retry").json()["sources"]
        assert source["state"] == "waiting" and not source["can_retry"]
        assert source["reason_code"] == "waiting_for_text"

    queued = []
    monkeypatch.setattr(jobs, "async_task", lambda task, pk: queued.append(pk))

    def offline(blob):
        raise VolumeOffline("private volume name")

    with monkeypatch.context() as drive, django_capture_on_commit_callbacks(execute=True):
        drive.setattr(type(version.blob), "path", property(offline))
        assert extraction.run_extraction(reading.pk) == "failed"
        assert not queued
    assert queued == [first[1].get().pk, second[1].get().pk]
    for url, items in (first, second):
        jobs.execute(items.get().pk)
        source, = client.get(url).json()["sources"]
        assert source["state"] == "failed" and source["can_retry"]
        assert source["reason_code"] == "volume_offline" and "private" not in str(source)

    for url, items in (second, first, first):
        assert client.post(url + "/retry").json()["state"] == "queued"
    assert version.extraction_runs.count() == 2
    replacement = process(version)
    assert replacement.status == "ready"
    for url, items in (first, second):
        jobs.execute(items.get().pk)
        assert items.get().run == replacement and items.get().rows.count() == 1
        assert client.post(url + "/retry").json()["state"] == "completed"
    assert version.extraction_runs.count() == 2


@pytest.mark.parametrize(("status", "step", "code"), [
    ("needs_review", "locked", "locked"),
    ("needs_review", "verify", "integrity"),
    ("unsupported", "", "unsupported"),
])
def test_unusable_readings_do_not_poll_or_retry_forever(user, client, status, step, code):
    blocked = ingest(user, CSV, "unavailable.csv")
    ready = ingest(user, CSV, "ready.csv")
    assert process(ready).status == "ready"
    blocked.extraction_runs.update(status=status, failed_step=step, error="private details")
    url, items = start(client, blocked, ready)
    for item in items:
        jobs.execute(item.pk)
    body = client.post(url + "/retry").json()
    assert body["state"] == "partial" and body["needs_review"]
    problem, complete = body["sources"]
    assert problem["review"] is None and complete["review"] == {"total": 1, "reviewed": 0}
    assert problem["reason_code"] == code and "private" not in str(problem)
    assert not problem["can_retry"] and not complete["can_retry"]
    assert blocked.extraction_runs.count() == ready.extraction_runs.count() == 1
    assert items.last().rows.count() == 1


def test_disconnected_drive_does_not_exhaust_attempts_or_move_the_checkpoint(user, client, monkeypatch):
    version = ingest(user, CSV, "later.csv")
    assert process(version).status == "ready"
    url, items = start(client, version)
    pk = items.get().pk

    def offline(item, blocks):
        raise FileNotFoundError("private path")

    with monkeypatch.context() as storage:
        storage.setattr(jobs, "rows_for", offline)
        for _ in range(4):
            jobs.execute(pk)
            item = items.get()
            assert item.state == "waiting" and item.attempts == item.cursor == 0
        source, = client.post(url + "/retry").json()["sources"]
        assert source["reason_code"] == "waiting_for_drive" and not source["can_retry"]
    jobs.execute(pk)
    assert items.get().state == "completed" and items.get().rows.count() == 1


def test_old_checkpoint_cannot_mix_statement_rules(user, client):
    version = ingest(user, CSV, "previous.csv")
    process(version)
    url, items = start(client, version)
    items.update(rule="statement-v2", cursor=1)
    jobs.execute(items.get().pk)
    source, = client.get(url).json()["sources"]
    assert source["state"] == "failed" and source["reason_code"] == "source_changed"
    assert not source["can_retry"] and not items.get().rows.exists()


def test_legacy_pdf_checkpoint_restarts_while_complete_pdf_rows_remain_reviewable(user, client):
    complete = ingest(user, statement_pdf(), "complete.pdf")
    partial = ingest(user, statement_pdf(pages=6), "partial.pdf")
    worksheet = ingest(user, CSV, "statement.csv")
    for version in (complete, partial, worksheet):
        assert process(version).status == "ready"

    complete_url, complete_items = start(client, complete)
    partial_url, partial_items = start(client, partial)
    _, worksheet_items = start(client, worksheet)
    assert worksheet_items.get().rule == jobs.RULE
    assert complete_items.get().rule == partial_items.get().rule == jobs.PDF_RULE
    jobs.execute(complete_items.get().pk)
    jobs.execute(partial_items.get().pk)
    assert complete_items.get().state == "completed"
    before = partial_items.get()
    assert before.state == "queued" and before.cursor > 0
    old_rows = list(before.rows.values_list("fingerprint", flat=True))
    assert old_rows
    reviews = client.get(f"{complete_url}/results").json()["rows"]
    first, second = reviews[:2]
    response = client.post(f"{complete_url}/results/{first['id']}/review", {
        "action": "accept", "values": {**first["values"], "currency": "CAD"},
    }, format="json")
    assert response.status_code == 200
    current = TransactionDecision.objects.get(anchor_id=response.json()["anchor"])
    assert current.provenance["rule"] == jobs.PDF_RULE
    complete_items.update(rule=jobs.RULE)
    partial_items.update(rule=jobs.RULE)

    jobs.execute(before.pk)
    after = partial_items.get()
    source, = client.get(partial_url).json()["sources"]
    assert (after.state, after.cursor, source["reason_code"]) == ("failed", before.cursor, "source_changed")
    assert not source["can_retry"]
    assert list(after.rows.values_list("fingerprint", flat=True)) == old_rows

    response = client.post(f"{complete_url}/results/{second['id']}/review", {
        "action": "accept", "values": {**second["values"], "currency": "CAD"},
    }, format="json")
    assert response.status_code == 200
    saved = TransactionDecision.objects.get(anchor_id=response.json()["anchor"])
    assert saved.anchor.quote and saved.provenance["rule"] == jobs.RULE


def test_late_analysis_cannot_publish_after_recovery(user, client, monkeypatch):
    version = ingest(user, CSV, "checkpoint.csv")
    assert process(version).status == "ready"
    url, items = start(client, version)
    original = jobs.rows_for

    def reclaimed(item, blocks):
        rows = original(item, blocks)
        items.update(updated_at=timezone.now() - timedelta(hours=1))
        jobs.reconcile()
        assert items.get().state == "queued"
        return rows

    with monkeypatch.context() as worker:
        worker.setattr(jobs, "rows_for", reclaimed)
        jobs.execute(items.get().pk)
    assert not items.get().rows.exists() and items.get().cursor == 0
    jobs.execute(items.get().pk)
    assert items.get().rows.count() == 1
    assert client.get(url).json()["state"] == "completed"
