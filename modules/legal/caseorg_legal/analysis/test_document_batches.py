"""Bounded job recovery and batched UI scope must agree with single-source decisions."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import LabelAlias, UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction

from .document_models import DocumentJob, DocumentJobItem
from .services import document_jobs as jobs
from .test_document_jobs import BASE, CSV, start


@pytest.mark.django_db(transaction=True)
def test_reconcile_survives_broker_reconnect_across_pages(user, monkeypatch):
    case = Proceeding.objects.get(code="C1")
    _, version, _ = make_source(user, case, "EV-8100", [("test", "embedded")])
    group = DocumentJob.objects.bulk_create([
        DocumentJob(proceeding=case, actor=user, request_id=uuid4()) for _ in range(102)
    ])
    items = DocumentJobItem.objects.bulk_create([DocumentJobItem(job=j, version=version) for j in group])
    delivered = []

    def broker(task, pk):
        delivered.append(pk)
        if len(delivered) == 1:
            DocumentJobItem.objects.filter(pk=items[-2].pk).update(state="cancelled")
            job = DocumentJob.objects.create(proceeding=case, actor=user, request_id=uuid4())
            DocumentJobItem.objects.create(job=job, version=version)
            connection.close()  # ORM broker recycles after commit, before the next fetch.

    monkeypatch.setattr(jobs, "async_task", broker)
    jobs.reconcile()
    assert delivered == [i.pk for i in items if i != items[-2]]


def test_selection_cannot_combine_another_items_bytes_with_a_visible_label(user, client):
    case = Proceeding.objects.get(code="C1")
    item, previous, old = make_source(user, case, "EV-8101", [("old", "embedded")], "shared")
    _, allowed, copy = make_source(user, case, item.label, [("new", "embedded")], "permitted")
    other, _, _ = make_source(user, case, "EV-8102", [("old", "embedded")], "shared")
    LabelAlias.objects.create(label="EV-8000", evidence_item=item)
    copy.received_from = "Permitted"
    copy.save(update_fields=["received_from"])
    other.copied_from, other.copied_from_version = item, previous.number
    other.save(update_fields=["copied_from", "copied_from_version"])
    Restriction.objects.create(acquisition=old, category="sealed", created_by=user)
    sources = [{"label": "EV-8000", "version": allowed.number}, {"label": other.label, "version": 1}]
    payload = {"request_id": str(uuid4()), "sources": sources}
    response = client.post(BASE, payload, format="json")
    assert response.status_code == 202
    url = BASE + "/" + response.json()["id"]
    assert [s["label"] for s in client.get(url).json()["sources"]] == [item.label, other.label]
    listing = client.get("/api/proceedings/C1/evidence").json()
    assert listing[0]["received_from"] == "Permitted" and listing[0]["version_count"] == 1
    assert listing[0]["version"]["sha256"] == allowed.blob.sha256
    assert listing[1]["copied_from"] is None
    assert not policy.decide(user, case, version=previous).allowed
    sources[0]["version"] = previous.number
    assert client.post(BASE, {**payload, "request_id": str(uuid4())}, format="json").status_code == 404
    item.trashed_at = timezone.now()
    item.save(update_fields=["trashed_at"])
    assert client.get(url).status_code == client.get(url + "/results").status_code == 404
    assert client.get(BASE).json() == []


def test_run_history_pages_keep_scope_and_order_when_the_cursor_source_is_revoked(user, client):
    case = Proceeding.objects.get(code="C1")
    allowed = ingest(user, CSV, "history.csv")
    revoked = ingest(user, CSV, "history-copy.csv")
    runs = DocumentJob.objects.bulk_create([
        DocumentJob(proceeding=case, actor=user, request_id=uuid4()) for _ in range(24)
    ])
    # Several runs can share a creation timestamp. The ID is the stable tie-breaker.
    created = timezone.now()
    DocumentJob.objects.filter(pk__in=[run.pk for run in runs]).update(created_at=created)
    ordered = sorted(runs, key=lambda run: run.pk, reverse=True)
    DocumentJob.objects.filter(pk=ordered[-1].pk).update(created_at=created - timedelta(days=1))
    DocumentJobItem.objects.bulk_create([
        DocumentJobItem(job=run, version=revoked if i in (20, 21) else allowed,
                        operation="mentions" if i == 0 else "statements")
        for i, run in enumerate(ordered)
    ])
    url = f"{BASE}/history"
    first = client.get(url)
    assert first.status_code == 200
    assert first["Cache-Control"] == "private, no-store"
    page = first.json()
    assert [r["id"] for r in page["runs"]] == [str(run.pk) for run in ordered[1:21]]
    assert client.get(BASE).json() == page["runs"]  # Existing clients still get a list.
    assert page["next"]
    # Drop one result on the next page; also drop the source of an already-seen run.
    UseGrant.objects.filter(acquisition__evidence_item=revoked.evidence_item).update(status="revoked")
    second = client.get(url, {"before": page["next"]}).json()
    assert second["next"] is None
    assert [r["id"] for r in second["runs"]] == [str(run.pk) for run in ordered[22:]]
    assert client.get(url, {"before": "invalid"}).status_code == 400
    assert client.get(url, {"before": page["next"], "operation": "mentions"}).status_code == 400
    assert client.get(url.replace("/C1/", "/C2/"), {"before": page["next"]}).status_code == 400
    names = client.get(url, {"operation": "mentions"}).json()
    assert [r["id"] for r in names["runs"]] == [str(ordered[0].pk)] and names["next"] is None


def test_revocation_during_processing_discards_results(user, client, monkeypatch):
    version = ingest(user, CSV, "review.csv")
    process(version)
    url, items = start(client, version)
    original = jobs.rows_for

    def revoke(item, blocks):
        result = original(item, blocks)
        UseGrant.objects.filter(acquisition__blob=version.blob).update(status="revoked")
        return result

    monkeypatch.setattr(jobs, "rows_for", revoke)
    jobs.execute(items.get().pk)
    item = items.get()
    assert item.state == "cancelled" and not item.rows.exists() and not item.preview
    assert client.get(url + "/results").status_code == 404


def test_batch_query_growth(user, client):
    case = Proceeding.objects.get(code="C1")
    counts = []
    sources = []
    for n in range(1, 101):
        item, version, _ = make_source(user, case, f"EV-{8200+n}", [("row", "embedded")])
        sources.append({"label": item.label, "version": version.number})
        if n not in (1, 10, 100):
            continue
        with CaptureQueriesContext(connection) as submit:
            response = client.post(BASE, {"request_id": str(uuid4()), "sources": sources}, format="json")
        assert response.status_code == 202
        with CaptureQueriesContext(connection) as refresh:
            status = client.get(BASE + "/" + response.json()["id"]).json()
        with CaptureQueriesContext(connection) as listing:
            rows = client.get("/api/proceedings/C1/evidence").json()
        assert len(rows) == len(status["sources"]) == n
        assert all(not source["stale"] for source in status["sources"])
        assert all(row["version"]["extraction"]["generation"] == 1 for row in rows)
        counts.append((len(submit), len(refresh), len(listing)))
    # Measure request SQL only, not the one post-commit broker message per work item.
    for samples in zip(*counts):
        assert max(samples) - min(samples) <= 3, counts


def test_completed_batch_reconciles_each_statement_without_per_source_queries(user, client):
    sources = []
    counts = []
    for index, (account, month) in enumerate([("001", "01"), ("001", "03"), ("002", "02")]):
        version = ingest(user, CSV, f"monthly-{index}.csv")
        process(version)
        sources.append({
            "label": version.evidence_item.label, "version": version.number,
            "options": {"currency": "CAD", "account_ref": account, "period_start": f"2024-{month}-01",
                        "period_end": f"2024-{month}-" + ("29" if month == "02" else "31"),
                        "opening": "0", "closing": "10.25", "convention": "credit_increases"},
        })
        if len(sources) == 2:
            continue
        response = client.post(BASE, {"request_id": str(uuid4()), "sources": sources}, format="json")
        assert response.status_code == 202
        job = response.json()["id"]
        url = f"{BASE}/{job}"
        for item in DocumentJobItem.objects.filter(job_id=job).order_by("pk"):
            jobs.execute(item.pk)
        if len(sources) == 1:
            row = client.get(url + "/results").json()["rows"][0]
            review = client.post(f"{url}/results/{row['id']}/review",
                                 {"action": "accept", "values": row["values"]}, format="json")
            assert review.status_code == 200
        with CaptureQueriesContext(connection) as refresh:
            status = client.get(url).json()["sources"]
        counts.append(len(refresh))
        assert status[0]["balance"]["status"] == "balanced"
    assert [s["balance"]["unreviewed"] for s in status] == [0, 1, 1]
    gap = [{"start": "2024-02-01", "end": "2024-02-29"}]
    assert [s["missing_periods"] for s in status] == [gap, gap, []]
    assert counts[1] <= counts[0] + 1, counts
