"""End-to-end qualification of multi-day outage recovery across extraction, link automation, and sync."""

import io
import urllib.error
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents import numbering
from caseorg_core.documents.models import UseGrant
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.extraction import fixtures as extraction_fixtures
from caseorg_core.extraction import jobs as extraction_jobs
from caseorg_core.extraction import pdf as extraction_pdf
from caseorg_core.extraction import sheets as extraction_sheets
from caseorg_core.extraction import workbook_review
from caseorg_core.extraction.models import ExtractionRun, WorkbookReview
from caseorg_core.extraction.tests import ingest, process, user  # noqa: F401
from caseorg_core.sync import client as sync_client
from caseorg_core.sync import labels as sync_labels
from caseorg_core.sync import rows as sync_rows
from caseorg_core.sync import serializer as sync_serializer
from caseorg_core.sync import tasks as sync_tasks
from caseorg_core.sync.identity import current_replica, uuid_for
from caseorg_core.sync.models import LabelBlock, Replica, SyncConflict, SyncPeer
from caseorg_core.sync.test_sync_s4 import (
    BLOCK,
    EMPTY_PULL,
    HELLO_OK,
    HUB_UUID,
    V1,
    CaptureTransport,
    _case,
    _peer,
    staff,  # noqa: F401
)
from caseorg_core.sync.transport import HttpTransport, Offline
from caseorg_core.tasks.models import Task

from .link_models import LinkAutomation, LinkWorkItem
from .services import link_backfill, link_jobs
from .test_evidence_matching import receipt_case  # noqa: F401

pytestmark = pytest.mark.django_db
State = LinkWorkItem.State


def _drain_link_work(work, limit=20):
    for _ in range(limit):
        work.refresh_from_db()
        if work.state != State.QUEUED:
            break
        link_jobs.execute(work.pk)
    work.refresh_from_db()
    return work.state


# --------------------------------------------------------------------------- 1. Multi-day extraction outage


def test_seven_day_extraction_outage_reclaims_options_and_converges(user, monkeypatch):
    """A 7-day outage leaves running/pending runs and an offline volume; bounded reconcile converges all to READY."""
    outage_start = timezone.now() - timedelta(days=7)
    proceeding = Proceeding.objects.get(code="C1")
    enqueued: list[int] = []
    monkeypatch.setattr(extraction_jobs, "_enqueue", enqueued.append)
    monkeypatch.setattr(extraction_jobs, "RECONCILE_BATCH", 2)

    # Doc A: PDF with force_ocr left RUNNING for 7 days (will also face a late ghost worker).
    pdf_ver = ingest(user, extraction_fixtures.statement_pdf(), "outage-ocr.pdf")
    pdf_run = extraction_jobs.queue_extraction(pdf_ver, force_ocr=True)
    ExtractionRun.objects.filter(pk=pdf_run.pk).update(
        status=ExtractionRun.Status.RUNNING, attempts=1, queued_at=outage_start, started_at=outage_start,
    )
    ghost_snapshot = ExtractionRun.objects.get(pk=pdf_run.pk)

    # Doc B: XLSX with workbook_review left RUNNING for 7 days.
    xlsx_ver = ingest(user, extraction_fixtures.statement_xlsx(), "outage-review.xlsx")
    assert process(xlsx_ver).status == ExtractionRun.Status.READY
    wb_run = workbook_review.queue(user, proceeding, xlsx_ver, ["rows"])
    ExtractionRun.objects.filter(pk=wb_run.pk).update(
        status=ExtractionRun.Status.RUNNING, attempts=1, queued_at=outage_start + timedelta(minutes=1),
        started_at=outage_start + timedelta(minutes=1),
    )

    # Doc C: CSV left RUNNING with missing started_at (corrupted stale running).
    csv_corrupt_ver = ingest(user, b"Date,Debit\n2026-02-10,11.00\n", "outage-null-start.csv")
    csv_corrupt_run = csv_corrupt_ver.extraction_runs.get()
    ExtractionRun.objects.filter(pk=csv_corrupt_run.pk).update(
        status=ExtractionRun.Status.RUNNING, attempts=1, queued_at=outage_start + timedelta(minutes=2),
        started_at=None,
    )

    # Doc D & E: Stranded PENDING runs from 7 days ago.
    pending_runs = []
    for i in range(3):
        ver = ingest(user, f"Date,Debit\n2026-02-1{i},2{i}.00\n".encode(), f"outage-pending-{i}.csv")
        run = ver.extraction_runs.get()
        ExtractionRun.objects.filter(pk=run.pk).update(
            status=ExtractionRun.Status.PENDING, queued_at=outage_start + timedelta(minutes=10 + i),
        )
        pending_runs.append(run)

    # Doc F: RUNNING run that already hit MAX_ATTEMPTS before the outage -> abandoned, then retried.
    exhausted_ver = ingest(user, b"Date,Debit\n2026-02-19,99.00\n", "outage-exhausted.csv")
    exhausted_run = exhausted_ver.extraction_runs.get()
    ExtractionRun.objects.filter(pk=exhausted_run.pk).update(
        status=ExtractionRun.Status.RUNNING, attempts=extraction_jobs.MAX_ATTEMPTS,
        queued_at=outage_start + timedelta(minutes=3), started_at=outage_start + timedelta(minutes=3),
    )

    # Doc G: PDF with force_ocr on an offline volume that fails during outage, then comes back online.
    offline_ver = ingest(user, extraction_fixtures.statement_pdf(), "outage-offline-vol.pdf")
    offline_run = extraction_jobs.queue_extraction(offline_ver, force_ocr=True)
    with monkeypatch.context() as drive_down:
        drive_down.setattr(type(offline_ver.blob), "path", property(lambda _b: (_ for _ in ()).throw(VolumeOffline("usb"))))
        assert extraction_jobs.run_extraction(offline_run.pk) == "failed"
    offline_run.refresh_from_db()
    assert offline_run.status == ExtractionRun.Status.FAILED and offline_run.failed_step == "volume_offline"

    # Reconcile tick 1: bounded by RECONCILE_BATCH=2 per bucket (2 pending, 2 running).
    enqueued.clear()
    tick1 = extraction_jobs.reconcile()
    assert tick1["requeued"] == 2
    assert tick1["recovered"] + tick1["abandoned"] == 2
    assert len(enqueued) <= 4

    # Verify options survived reclaim before execution.
    pdf_run.refresh_from_db()
    wb_run.refresh_from_db()
    assert pdf_run.status == ExtractionRun.Status.PENDING and pdf_run.details == {"force_ocr": True}
    assert wb_run.status == ExtractionRun.Status.PENDING and wb_run.details == {"workbook_review": True}
    assert WorkbookReview.objects.filter(run=wb_run).exists()

    # Execute tick 1 work, injecting a late ghost worker on pdf_run while the reclaimed worker is RUNNING.
    real_pdf_extract = extraction_pdf.extract
    ghost_checked = False

    def pdf_with_ghost(*args, **kwargs):
        nonlocal ghost_checked
        if not ghost_checked and kwargs.get("force_ocr"):
            ghost_checked = True
            assert extraction_jobs._fail(ghost_snapshot, "worker", "Ghost failure") is False
            fake_result = extraction_pdf.Extracted(
                pages=[extraction_pdf.PageText(
                    page=1, origin="ocr", text="GHOST", words=[], width=100, height=100, rotation=0, geometry={},
                )],
                ocr_pages=[1],
                rendition_path=None,
            )
            assert extraction_jobs._publish(ghost_snapshot, fake_result, []) is False
        return real_pdf_extract(*args, **kwargs)

    monkeypatch.setattr(extraction_pdf, "extract", pdf_with_ghost)
    for pk in list(enqueued):
        extraction_jobs.run_extraction(pk)
    assert ghost_checked is True

    # Subsequent reconcile ticks drain remaining bounded batches until idle.
    for _ in range(4):
        enqueued.clear()
        tick = extraction_jobs.reconcile()
        for pk in list(enqueued):
            extraction_jobs.run_extraction(pk)
        if tick["requeued"] == 0 and tick["recovered"] == 0 and tick["abandoned"] == 0:
            break

    # Verify abandoned exhausted run and retry it + retry the volume that came back online.
    exhausted_run.refresh_from_db()
    assert exhausted_run.status == ExtractionRun.Status.FAILED and exhausted_run.failed_step == "worker"
    retried_exhausted = extraction_jobs.retry(exhausted_run)
    retried_offline = extraction_jobs.retry(offline_run)
    assert retried_offline.details == {"force_ocr": True}
    assert extraction_jobs.run_extraction(retried_exhausted.pk) == "ready"
    assert extraction_jobs.run_extraction(retried_offline.pk) == "ready"

    # Final convergence checks across every single document.
    pdf_run.refresh_from_db()
    assert pdf_run.status == ExtractionRun.Status.READY
    assert pdf_run.details.get("force_ocr") is True
    assert not pdf_run.blocks.filter(text="GHOST").exists()

    wb_run.refresh_from_db()
    assert wb_run.status == ExtractionRun.Status.READY
    assert wb_run.details.get("included_hidden") == ["rows"]
    assert not WorkbookReview.objects.filter(run=wb_run).exists()

    csv_corrupt_run.refresh_from_db()
    assert csv_corrupt_run.status == ExtractionRun.Status.READY and csv_corrupt_run.blocks.exists()

    for run in pending_runs:
        run.refresh_from_db()
        assert run.status == ExtractionRun.Status.READY and run.blocks.exists()

    retried_exhausted.refresh_from_db()
    retried_offline.refresh_from_db()
    assert retried_exhausted.status == ExtractionRun.Status.READY
    assert retried_offline.status == ExtractionRun.Status.READY and retried_offline.details.get("force_ocr") is True


# --------------------------------------------------------------------------- 2. Multi-day link-automation backlog


def test_seven_day_link_automation_backlog_cursor_sweep_and_stale_reclaim(user, receipt_case, monkeypatch):
    """Multi-day link backlog sweeps across pages, enforces consent boundaries, catches wave 2, and reclaims stale jobs."""
    now = timezone.now()
    opt_in_at = now - timedelta(days=7)
    other_case = Proceeding.objects.get(code="C2")
    monkeypatch.setattr(link_backfill, "LIMIT", 3)

    # Pre-opt-in historical runs (queued and finished BEFORE recovery_since) -> MUST NOT be auto-queued.
    hist_c1_item, hist_c1_ver, _ = make_source(user, receipt_case, "EV-9001", [("Historical C1.", "embedded")])
    hist_c2_item, hist_c2_ver, _ = make_source(user, other_case, "EV-9002", [("Historical C2.", "embedded")])
    ExtractionRun.objects.filter(version__in=[hist_c1_ver, hist_c2_ver]).update(
        queued_at=opt_in_at - timedelta(days=3), finished_at=opt_in_at - timedelta(days=2),
    )

    # Enable automation on both proceedings and backdate recovery_since by 7 days.
    link_jobs.set_enabled(receipt_case, user, True)
    link_jobs.set_enabled(other_case, user, True)
    LinkAutomation.objects.filter(actor=user, proceeding__in=[receipt_case, other_case]).update(
        recovery_since=opt_in_at, recovery_cursor=None,
    )
    cfg_c1 = LinkAutomation.objects.get(proceeding=receipt_case, actor=user)
    cfg_c2 = LinkAutomation.objects.get(proceeding=other_case, actor=user)

    # Run queued BEFORE recovery_since that finished AFTER recovery_since -> MUST be recovered.
    _, cross_ver, _ = make_source(user, receipt_case, "EV-9003", [("R-1709 boundary reading.", "embedded")])
    cross_run = cross_ver.extraction_runs.get()
    ExtractionRun.objects.filter(pk=cross_run.pk).update(
        queued_at=opt_in_at - timedelta(days=1), finished_at=opt_in_at + timedelta(days=1),
    )
    LinkWorkItem.objects.filter(reading=cross_run).delete()  # simulate missed signal during outage

    # Wave 1: 10+ missed readings across both proceedings (> LIMIT=3 per proceeding).
    wave1_c1_runs = [cross_run.pk]
    for i in range(7):
        _, ver, _ = make_source(user, receipt_case, f"EV-910{i}", [(f"R-1709 wave1 c1 #{i}.", "embedded")])
        run = ver.extraction_runs.get()
        ExtractionRun.objects.filter(pk=run.pk).update(
            queued_at=opt_in_at + timedelta(hours=i + 1), finished_at=opt_in_at + timedelta(hours=i + 2),
        )
        LinkWorkItem.objects.filter(reading=run).delete()
        wave1_c1_runs.append(run.pk)

    wave1_c2_runs = []
    for i in range(5):
        _, ver, _ = make_source(user, other_case, f"EV-920{i}", [(f"Wave1 c2 #{i}.", "embedded")])
        run = ver.extraction_runs.get()
        ExtractionRun.objects.filter(pk=run.pk).update(
            queued_at=opt_in_at + timedelta(hours=i + 1), finished_at=opt_in_at + timedelta(hours=i + 2),
        )
        LinkWorkItem.objects.filter(reading=run).delete()
        wave1_c2_runs.append(run.pk)

    # Revoked UseGrant item -> MUST be skipped.
    _, revoked_ver, revoked_copy = make_source(user, receipt_case, "EV-9301", [("Revoked.", "embedded")])
    revoked_run = revoked_ver.extraction_runs.get()
    LinkWorkItem.objects.filter(reading=revoked_run).delete()
    UseGrant.objects.filter(acquisition=revoked_copy).update(status=UseGrant.Status.REVOKED)

    # Other-area item -> MUST be skipped.
    other_area_item, other_area_ver, _ = make_source(user, receipt_case, "EV-9302", [("Other area.", "embedded")])
    other_area_run = other_area_ver.extraction_runs.get()
    LinkWorkItem.objects.filter(reading=other_area_run).delete()
    other_area_item.area = "court_documents"
    other_area_item.save(update_fields=["area"])

    # Cancelled LinkWorkItem -> MUST NOT be re-queued.
    _, cancelled_ver, _ = make_source(user, receipt_case, "EV-9303", [("Cancelled.", "embedded")])
    cancelled_run = cancelled_ver.extraction_runs.get()
    cancelled_work = LinkWorkItem.objects.get(reading=cancelled_run)
    link_jobs.cancel(receipt_case, user, cancelled_work.pk)

    # Stale RUNNING LinkWorkItems stuck during the 7-day outage:
    # (a) expired lease with attempts < MAX_ATTEMPTS -> reclaimed to QUEUED & ghost worker fenced
    _, stale_ver, _ = make_source(user, receipt_case, "EV-9304", [("R-1709 stale lease.", "embedded")])
    stale_work = LinkWorkItem.objects.get(reading=stale_ver.extraction_runs.get())
    old_lease = now - timedelta(days=7)
    LinkWorkItem.objects.filter(pk=stale_work.pk).update(state=State.RUNNING, lease_until=old_lease, attempts=1)

    # (b) RUNNING with lease_until=None (corrupted/stuck without lease) -> reclaimed to QUEUED
    _, nol_ver, _ = make_source(user, receipt_case, "EV-9305", [("R-1709 null lease.", "embedded")])
    nol_work = LinkWorkItem.objects.get(reading=nol_ver.extraction_runs.get())
    LinkWorkItem.objects.filter(pk=nol_work.pk).update(state=State.RUNNING, lease_until=None, attempts=1)

    # (c) expired lease with attempts == MAX_ATTEMPTS -> FAILED (worker_timeout)
    _, timed_out_ver, _ = make_source(user, receipt_case, "EV-9306", [("R-1709 timed out.", "embedded")])
    timed_out_work = LinkWorkItem.objects.get(reading=timed_out_ver.extraction_runs.get())
    LinkWorkItem.objects.filter(pk=timed_out_work.pk).update(
        state=State.RUNNING, lease_until=old_lease, attempts=link_jobs.MAX_ATTEMPTS,
    )

    # Sweep 1: bounded page advances recovery_cursor and reclaims stale RUNNING items.
    link_jobs.reconcile()
    cfg_c1.refresh_from_db()
    cfg_c2.refresh_from_db()
    assert cfg_c1.recovery_cursor is not None
    assert cfg_c2.recovery_cursor is not None

    # Stale RUNNING items were reclaimed or timed out immediately on tick 1.
    stale_work.refresh_from_db()
    nol_work.refresh_from_db()
    timed_out_work.refresh_from_db()
    assert stale_work.state == State.QUEUED and stale_work.lease_until is None
    assert nol_work.state == State.QUEUED and nol_work.lease_until is None
    assert timed_out_work.state == State.FAILED and timed_out_work.reason == "worker_timeout"

    # Fence check: ghost worker holding old_lease cannot finish over the reclaimed work item.
    _, _, fresh_lease = link_jobs._acquire(stale_work.pk)
    link_jobs._finish(stale_work.pk, old_lease, State.COMPLETE)
    stale_work.refresh_from_db()
    assert stale_work.state == State.RUNNING and stale_work.lease_until == fresh_lease
    link_jobs._finish(stale_work.pk, fresh_lease, State.QUEUED)
    assert _drain_link_work(stale_work) == State.COMPLETE
    assert _drain_link_work(nol_work) == State.COMPLETE

    # Continue sweeping until both configs complete their full cursor pass (recovery_cursor resets to None).
    cursors_c1 = [cfg_c1.recovery_cursor]
    c1_completed = False
    c2_completed = False
    for _ in range(10):
        link_jobs.reconcile()
        cfg_c1.refresh_from_db()
        cfg_c2.refresh_from_db()
        if not c1_completed:
            cursors_c1.append(cfg_c1.recovery_cursor)
            if cfg_c1.recovery_cursor is None:
                c1_completed = True
        if cfg_c2.recovery_cursor is None:
            c2_completed = True
        if c1_completed and c2_completed:
            break
    assert c1_completed and c2_completed
    non_null = [c for c in cursors_c1 if c is not None]
    assert non_null == sorted(non_null) and len(non_null) >= 2

    # Verify Wave 1 completeness and strict exclusions.
    queued_c1_runs = set(LinkWorkItem.objects.filter(automation=cfg_c1, state=State.QUEUED).values_list("reading_id", flat=True))
    queued_c2_runs = set(LinkWorkItem.objects.filter(automation=cfg_c2, state=State.QUEUED).values_list("reading_id", flat=True))
    assert set(wave1_c1_runs) <= queued_c1_runs
    assert set(wave1_c2_runs) <= queued_c2_runs
    for excluded_run in (
        hist_c1_ver.extraction_runs.get().pk,
        hist_c2_ver.extraction_runs.get().pk,
        revoked_run.pk,
        other_area_run.pk,
    ):
        assert not LinkWorkItem.objects.filter(reading_id=excluded_run).exists()
    cancelled_work.refresh_from_db()
    assert cancelled_work.state == State.CANCELLED
    assert LinkWorkItem.objects.filter(reading=cancelled_run).count() == 1

    wave1_total = LinkWorkItem.objects.count()

    # Wave 2 arrives AFTER recovery_cursor reset to None (missed signals during a second outage).
    wave2_runs = []
    for i in range(4):
        proc = receipt_case if i < 2 else other_case
        _, ver, _ = make_source(user, proc, f"EV-940{i}", [(f"R-1709 wave2 #{i}.", "embedded")])
        run = ver.extraction_runs.get()
        LinkWorkItem.objects.filter(reading=run).delete()
        wave2_runs.append(run.pk)

    c1_wave2_done = False
    c2_wave2_done = False
    for _ in range(15):
        link_jobs.reconcile()
        cfg_c1.refresh_from_db()
        cfg_c2.refresh_from_db()
        if all(LinkWorkItem.objects.filter(reading_id=pk).exists() for pk in wave2_runs[:2]) and cfg_c1.recovery_cursor is None:
            c1_wave2_done = True
        if all(LinkWorkItem.objects.filter(reading_id=pk).exists() for pk in wave2_runs[2:]) and cfg_c2.recovery_cursor is None:
            c2_wave2_done = True
        if c1_wave2_done and c2_wave2_done:
            break

    assert c1_wave2_done and c2_wave2_done
    for pk in wave2_runs:
        assert LinkWorkItem.objects.filter(reading_id=pk, state=State.QUEUED).count() == 1
    # Exactly 4 new work items added: zero duplicates for Wave 1, cancelled stays cancelled, history untouched.
    assert LinkWorkItem.objects.count() == wave1_total + 4
    cancelled_work.refresh_from_db()
    assert cancelled_work.state == State.CANCELLED
    assert not LinkWorkItem.objects.filter(
        reading_id__in=[hist_c1_ver.extraction_runs.get().pk, hist_c2_ver.extraction_runs.get().pk]
    ).exists()


# --------------------------------------------------------------------------- 3. Multi-day sync outage


def _encode_server_change(obj, seq: int) -> dict:
    model = type(obj)
    return {
        "seq": seq,
        "op": "U",
        "table": model._meta.db_table,
        "model": model._meta.label,
        "uuid": str(uuid_for(obj)),
        "fields": sync_rows.encode_row(obj, sync_rows.UuidCache()),
    }


def _bookkeeping_pull_change(seq: int, template_event: AuditEvent, action: str) -> dict:
    fields = {**sync_rows.encode_row(template_event, sync_rows.UuidCache()), "action": action}
    return {
        "seq": seq,
        "op": "U",
        "table": AuditEvent._meta.db_table,
        "model": "audit.AuditEvent",
        "class": "immutable",
        "uuid": str(uuid.uuid4()),
        "fields": fields,
    }


def test_seven_day_sync_outage_multi_batch_drain_and_convergence(staff, monkeypatch):
    """Spoke survives 502/503/504 outage windows, drains >3 rounds under MAX_ROUNDS, tops up labels, releases held rows."""
    # Pre-encode server-originated rows that the hub will send across 4 pull pages:
    # Page 1: child Task whose parent Proceeding is NOT on the spoke yet (must be held as waiting_parent).
    # Page 2: unrelated Party (child Task remains held).
    # Page 3: parent Proceeding (must release held child Task and resolve SyncConflict).
    # Page 4: final Party (has_more=False).
    parent_case = _case("OUTAGE-HUB")
    child_task = Task.objects.create(proceeding=parent_case, title="Hub task awaiting parent", created_by=staff.user)
    party_a = Party.objects.create(name="Outage Party A", kind=Party.Kind.PERSON)
    party_b = Party.objects.create(name="Outage Party B", kind=Party.Kind.PERSON)

    ch_child_task = _encode_server_change(child_task, seq=1)
    ch_party_a = _encode_server_change(party_a, seq=2)
    ch_parent_case = _encode_server_change(parent_case, seq=3)
    ch_party_b = _encode_server_change(party_b, seq=4)
    parent_uuid = uuid_for(parent_case)
    child_task_uuid = uuid_for(child_task)

    # Remove the hub-only rows locally so the spoke genuinely receives them via pull.
    Task.objects.filter(pk=child_task.pk).delete()
    Proceeding.objects.filter(pk=parent_case.pk).delete()
    Party.objects.filter(pk__in=[party_a.pk, party_b.pk]).delete()

    # Configure this copy as a paired spoke with a fresh baseline cursor.
    local_case = _case("OUTAGE-LOCAL")
    Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
    peer = _peer(last_pushed_cursor=sync_serializer.latest_cursor())

    # Label blocks: evidence series nearing exhaustion (6 left < LABEL_LOW_WATER=10); others healthy.
    me = current_replica().uuid
    for area in numbering.areas():
        series = numbering.series_for(area.slug)
        next_val = 45 if series == sync_labels.EVIDENCE else 1
        LabelBlock.objects.create(series=series, start=1, end=50, next_value=next_val, replica=me)

    # Accumulate a 7-day offline outbox backlog (7 local tasks -> 4 push batches at PUSH_BATCH=2).
    offline_titles = [f"Offline work day {d}" for d in range(1, 8)]
    for title in offline_titles:
        Task.objects.create(proceeding=local_case, title=title, created_by=staff.user)

    # Phase 1: Multiple 502 / 503 / 504 outage windows via real HttpTransport.
    for code in (502, 503, 504):
        err = urllib.error.HTTPError("https://hub.example", code, "Restarting", {}, io.BytesIO(b""))
        transport = HttpTransport()
        with patch.object(transport._opener, "open", side_effect=err), \
                patch.object(sync_client, "HttpTransport", return_value=transport):
            res = sync_tasks.run_background_sync()
        peer.refresh_from_db()
        assert res["status"] == peer.status == SyncPeer.Status.OFFLINE
        assert "restarting or being updated" in peer.status_detail
        assert Replica.objects.get(pk=1).role == Replica.Role.SPOKE
        assert peer.last_cursor == 0

    # Phase 2: Multi-page backlog drain with bounded MAX_ROUNDS=2 and mid-drain 503 interruption.
    pull_pages = {
        0: {"changes": [ch_child_task], "next_cursor": 1, "has_more": True, "blob_hashes": [], "latest_cursor": 4},
        1: {"changes": [ch_party_a], "next_cursor": 2, "has_more": True, "blob_hashes": [], "latest_cursor": 4},
        2: {"changes": [ch_parent_case], "next_cursor": 3, "has_more": True, "blob_hashes": [], "latest_cursor": 4},
        3: {"changes": [ch_party_b], "next_cursor": 4, "has_more": False, "blob_hashes": [], "latest_cursor": 4},
    }

    class MultiPageHubTransport(CaptureTransport):
        def __init__(self):
            super().__init__()
            self.fail_next_changes = False
            self.reserve_calls = 0
            self.pushed_changes: list[dict] = []

        def request_json(self, method, url, *, token=None, body=None):
            path = url.split("://", 1)[-1].split("/", 1)[-1]
            clean = path.split("?")[0]
            if clean.endswith("/labels/reserve"):
                self.reserve_calls += 1
                return super().request_json(method, url, token=token, body=body)
            if clean.endswith("/push"):
                self.calls.append(f"{method} /{clean}")
                self.pushed.append(body)
                self.pushed_changes.extend(body["changes"])
                bk = sum(1 for c in body["changes"] if c.get("model") == "audit.AuditEvent"
                         and (c.get("fields") or {}).get("action") == actions.SYNC_PULL_COMPLETED)
                return 200, {
                    "applied": len(body["changes"]), "skipped": 0, "bookkeeping": bk,
                    "conflicts": [], "integrity_alarms": [], "errors": [], "latest_cursor": 4,
                }
            if clean.endswith("/changes"):
                if self.fail_next_changes:
                    self.fail_next_changes = False
                    raise Offline("The server is restarting or being updated. Sync will try again shortly.")
                since = int(url.split("since=")[1].split("&")[0])
                self.calls.append(f"{method} /{clean}?since={since}")
                page = pull_pages.get(since, {**EMPTY_PULL[1], "next_cursor": since, "latest_cursor": 4})
                return 200, page
            return super().request_json(method, url, token=token, body=body)

    hub = MultiPageHubTransport()
    monkeypatch.setattr(sync_client, "PUSH_BATCH", 2)
    monkeypatch.setattr(sync_tasks, "MAX_ROUNDS", 2)
    real_sync_once = sync_client.sync_once
    monkeypatch.setattr(sync_client, "sync_once", lambda **kw: real_sync_once(transport=hub, max_batches=1, **kw))

    # Scheduled run 1: bounded to MAX_ROUNDS=2; still has_more=True.
    run1 = sync_tasks.run_background_sync()
    peer.refresh_from_db()
    assert run1["status"] == SyncPeer.Status.SYNCED and run1["has_more"] is True
    assert peer.last_cursor == 2
    # Label block was topped up ONCE for the low evidence series and not re-requested on round 2.
    assert hub.reserve_calls == 1
    assert LabelBlock.objects.filter(series=sync_labels.EVIDENCE, replica=me).count() == 2
    # Child task from page 1 is held waiting for its parent proceeding (cursor still advanced past page 1 & 2).
    held = SyncConflict.objects.get(row_uuid=child_task_uuid, status=SyncConflict.Status.PENDING)
    assert held.changed_fields == [f"waits:cases.Proceeding:{parent_uuid}"]
    assert not Task.objects.filter(title="Hub task awaiting parent").exists()
    saved_push_cursor = peer.last_pushed_cursor
    assert saved_push_cursor > 0

    # Transient mid-drain outage: peer goes OFFLINE, never unpairs, and keeps progress from run 1.
    hub.fail_next_changes = True
    interrupted = sync_tasks.run_background_sync()
    peer.refresh_from_db()
    assert interrupted["status"] == peer.status == SyncPeer.Status.OFFLINE
    assert Replica.objects.get(pk=1).role == Replica.Role.SPOKE
    assert peer.last_cursor == 2 and peer.last_pushed_cursor >= saved_push_cursor

    # Scheduled runs 2..4 finish draining every push and pull page across MAX_ROUNDS boundaries.
    final = None
    for _ in range(5):
        final = sync_tasks.run_background_sync()
        if not final.get("has_more"):
            break
    peer.refresh_from_db()
    assert final["status"] == peer.status == SyncPeer.Status.SYNCED
    assert final["has_more"] is False
    assert peer.last_cursor == 4
    assert hub.reserve_calls == 1  # never over-reserved across all catch-up rounds

    # Verify full convergence: held child task released once parent arrived, all pulled & pushed rows present.
    held.refresh_from_db()
    assert held.status == SyncConflict.Status.KEEP_SERVER and held.resolved_at is not None
    assert not SyncConflict.objects.filter(status=SyncConflict.Status.PENDING).exists()
    recovered_parent = Proceeding.objects.get(code="OUTAGE-HUB")
    recovered_child = Task.objects.get(title="Hub task awaiting parent")
    assert recovered_child.proceeding_id == recovered_parent.pk
    assert Party.objects.filter(name__in=["Outage Party A", "Outage Party B"]).count() == 2

    pushed_titles = {
        (c.get("fields") or {}).get("title")
        for c in hub.pushed_changes
        if c.get("model") == "tasks.Task"
    }
    assert set(offline_titles) <= pushed_titles

    # Phase 3: Quiescence & no audit bookkeeping storm when only sync activity entries travel.
    audit_count_after_drain = AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).count()
    assert audit_count_after_drain >= 1
    template_event = AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).first()
    pull_pages[4] = {
        "changes": [_bookkeeping_pull_change(5, template_event, actions.SYNC_PUSH_RECEIVED)],
        "next_cursor": 5, "has_more": False, "blob_hashes": [], "latest_cursor": 5,
    }
    quiet1 = sync_tasks.run_background_sync()
    quiet2 = sync_tasks.run_background_sync()
    assert quiet1["status"] == quiet2["status"] == SyncPeer.Status.SYNCED
    assert AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).count() == audit_count_after_drain
