"""An abandoned attempt must not publish over a later one or report a stale failure."""

from datetime import timedelta

import pytest

from caseorg_core.documents.volumes import VolumeOffline

from . import fixtures, jobs, pdf, sheets
from .models import ExtractionRun
from .tests import ingest, process, user  # noqa: F401 (fixture)


@pytest.mark.parametrize("failed", [True, False])
def test_late_attempt_cannot_finish_over_reclaimed_run(user, monkeypatch, failed):
    version = ingest(user, b"Date,Debit\n2026-02-10,1.00\n", "late.csv")
    run = version.extraction_runs.get()
    real = sheets.extract
    attempts = []

    def resume(old, *args, **kwargs):
        attempts.append(ExtractionRun.objects.get(pk=run.pk))
        if len(attempts) == 1:
            with monkeypatch.context() as expired:
                expired.setattr(jobs, "STALE_RUNNING", timedelta(seconds=-1))
                expired.setattr(jobs, "_enqueue", lambda pk: None)
                assert jobs.reconcile()["recovered"] == 1
            # The second worker claims and pauses in the handler while the old one tries to publish.
            assert jobs.run_extraction(run.pk) == "ready"
        else:
            assert attempts[1].attempts == attempts[0].attempts + 1
            if failed:
                assert jobs._fail(attempts[0], "worker", "Late failure") is False
            else:
                assert jobs._publish(attempts[0], real(old, *args, **kwargs), []) is False
            current = ExtractionRun.objects.get(pk=run.pk)
            assert current.status == "running" and not current.blocks.exists() and not current.error
        return real(old, *args, **kwargs)

    monkeypatch.setattr(sheets, "extract", resume)
    assert jobs.run_extraction(run.pk) == "skipped"
    run.refresh_from_db()
    assert run.status == "ready" and run.attempts == 2 and run.blocks.count() == 2
    assert run.profile == sheets.PIPELINE


def test_offline_volume_is_distinct_and_retry_keeps_force_ocr(user, monkeypatch):
    version = ingest(user, fixtures.statement_pdf(), "drive.pdf")
    run = jobs.queue_extraction(version, force_ocr=True)

    def offline(blob):
        raise VolumeOffline("private drive name")

    with monkeypatch.context() as drive:
        drive.setattr(type(version.blob), "path", property(offline))
        assert jobs.run_extraction(run.pk) == "failed"
    run.refresh_from_db()
    assert run.failed_step == "volume_offline"
    assert "private" not in run.error
    assert jobs.retry(run).details == {"force_ocr": True}


def test_source_gone_does_not_report_a_tool_failure(user, monkeypatch, tmp_path):
    version = ingest(user, b"Date,Amount\n2026-02-10,1.00\n", "drive.csv")
    monkeypatch.setattr(type(version.blob), "path", property(lambda blob: tmp_path / "missing"))
    run = process(version)
    assert run.status == "failed" and run.failed_step == "source_missing"
    assert not run.blocks.exists()


def test_locked_pdf_has_a_stable_reason(tmp_path, monkeypatch):
    class PDFPasswordIncorrect(Exception):
        pass

    def locked(path):
        raise PDFPasswordIncorrect("private details")

    monkeypatch.setattr(pdf.pdfplumber, "open", locked)
    with pytest.raises(pdf.StepFailed) as error:
        pdf._open(tmp_path / "locked.pdf")
    assert error.value.needs_review and error.value.step == "locked"
    assert "private" not in str(error.value)
