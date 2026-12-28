"""Recognize text on every page of a scan in the background, a few pages per queued job."""

from functools import partial
from time import monotonic
from uuid import uuid4

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import APIException

from .documents import scope
from .models import SourcePage, VisualReading
from .ocr_api import recognize, save_reading, usable
from .recognition_models import TextRecognition
from .visual_api import _render

State = TextRecognition.State
# One page takes at most about 22 seconds, so a job started within this budget ends before the queue's
# 90-second limit. Other queued work gets a turn between jobs.
JOB_SECONDS = 40
MAX_PAGES = 2000


class PageGone(Exception):
    """The run was stopped, replaced or lost access to its original."""


def enqueue(source_id, run):
    from django_q.tasks import async_task

    async_task("caseorg_osint.recognition.recognize_pages", source_id, str(run), save=False)


def start(inv, user, source):
    """Caller holds the locks. Continue an unfinished run, or go over a finished one again."""
    row = TextRecognition.objects.select_for_update().filter(acquisition=source).first()
    run = uuid4()
    if row is None:
        row = TextRecognition.objects.create(acquisition=source, requested_by=user, run=run)
    else:
        if row.state in (State.DONE, State.FAILED):
            row.next_page, row.with_text, row.blank, row.failed = 1, 0, 0, 0
        row.state, row.run, row.requested_by = State.RUNNING, run, user
        row.save()
    transaction.on_commit(partial(enqueue, source.pk, run))
    return row


def _source(source_id, user, *, lock=False):
    """Recheck access for every page. It can change while the job is queued or running."""
    inv, source = scope.worker_original(source_id, user, lock=lock)
    if source is None:
        raise PageGone
    return inv, source


def _advance(source_id, run, page, **changes):
    """Settle `page` once, even when the queue delivers the same job twice."""
    if not TextRecognition.objects.filter(acquisition=source_id, run=run, next_page=page, state=State.RUNNING).update(
            updated_at=timezone.now(), **changes):
        raise PageGone


def _read_page(source_id, run):
    """Settle one page. Return False after the last."""
    row = TextRecognition.objects.select_related("requested_by").filter(
        acquisition=source_id, run=run, state=State.RUNNING).first()
    if row is None:
        raise PageGone
    user, number = row.requested_by, row.next_page
    inv, source = _source(source_id, user)
    if row.page_count is not None and number > min(row.page_count, MAX_PAGES):
        _advance(source_id, run, number, state=State.DONE)
        return False
    readable = (VisualReading.objects.filter(acquisition=source, number=number).exists()
                or SourcePage.objects.filter(acquisition=source, number=number, text__regex=r"\S").exists())
    page_count, outcome, info, lines = row.page_count, "with_text", None, None
    # The first page also tells how many there are.
    if not readable or page_count is None:
        try:
            info, png = _render(source, number)
            page_count = info["page_count"]
            if not readable:
                lines = recognize(png)
                outcome = "with_text" if usable(lines) else "failed" if lines else "blank"
        except APIException:
            if page_count is None:
                _advance(source_id, run, number, state=State.FAILED)
                return False
            outcome = "failed"
    with transaction.atomic():
        inv, source = _source(source_id, user, lock=True)
        _advance(source_id, run, number, page_count=page_count, next_page=number + 1, **{outcome: F(outcome) + 1})
        if lines and outcome == "with_text":
            save_reading(inv, user, source, number, info, lines)
    return True


def recognize_pages(source_id, run):
    """Django Q entry point. A job that dies is delivered again and continues at the same page."""
    deadline = monotonic() + JOB_SECONDS
    try:
        while _read_page(source_id, run):
            if monotonic() > deadline:
                enqueue(source_id, run)
                return
    except PageGone:
        return
    except APIException:
        # The original itself failed verification. Another delivery cannot repair it.
        TextRecognition.objects.filter(acquisition=source_id, run=run, state=State.RUNNING).update(state=State.FAILED)
