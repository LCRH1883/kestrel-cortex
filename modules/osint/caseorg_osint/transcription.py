"""Hear bounded parts of a verified local recording, rechecking access before each read and write."""

from datetime import timedelta
from functools import partial
from math import isfinite
from time import monotonic
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from caseorg_core.chats.services import speech_engine
from caseorg_core.documents import media_sound

from . import speech_models
from .documents import scope
from .local_search import notify_readings
from .recordings import MAX_MOMENT
from .sound_reader import read_sound
from .transcription_models import TranscriptLine, Transcription, TranscriptionJob

State = TranscriptionJob.State
PART_SECONDS = 60
MIN_PART_SECONDS = 12
MAX_ATTEMPTS = 3
JOB_SECONDS = 22  # start another part only while there is room within the worker's 90-second timeout
HARD_SECONDS = 68
STALLED = timedelta(minutes=4)


class _Gone(Exception):
    """Access was withdrawn, the analyst stopped the job, or a newer delivery won."""


def enqueue(reading_id, run, offset, seconds=PART_SECONDS):
    from django_q.tasks import async_task

    async_task("caseorg_osint.transcription.transcribe", reading_id, str(run), offset, seconds, save=False)


def stalled(job):
    return job.state == State.RUNNING and timezone.now() - job.updated_at > STALLED


def start(source, user, name, language):
    """Caller has locked the investigation and source. Never mix two generations in one reading."""
    reading, _ = Transcription.objects.get_or_create(acquisition=source, model_name=name,
                                                      revision=speech_models.MODELS[name].revision, language=language)
    job = TranscriptionJob.objects.select_for_update().filter(transcription=reading).first()
    if job and (job.state == State.DONE or (job.state == State.RUNNING and not stalled(job))):
        return job, False
    if not job:
        job = TranscriptionJob(transcription=reading)
    job.queued_ms, job.attempts = job.done_ms, 0
    job.run, job.state, job.requested_by, job.error = uuid4(), State.RUNNING, user, ""
    job.save()
    transaction.on_commit(partial(enqueue, reading.pk, job.run, job.done_ms))
    return job, True


def _current(job):
    return TranscriptionJob.objects.filter(pk=job.pk, run=job.run, state=State.RUNNING, done_ms=job.done_ms,
                                           queued_ms=job.queued_ms, attempts=job.attempts)


def _source(job, *, lock=False):
    inv, source = scope.worker_original(job.transcription.acquisition_id, job.requested_by, lock=lock)
    if source is None or not _current(job).exists():
        raise _Gone
    return inv, source


def _heard(job, sound, deadline):
    """Check for a stop while the engine runs. Let the next delivery take up any unfinished part."""
    checked = 0

    def should_stop():
        nonlocal checked
        now = monotonic()
        if now - checked >= 1:
            _source(job)
            checked = now
        return now >= deadline

    reading = job.transcription
    try:
        return speech_engine.engine.transcribe(
            sound, model_dir=speech_models.folder(reading.model_name), words=True,
            language=reading.language or job.detected or None, should_stop=should_stop), False
    except speech_engine.Stopped as exc:
        if exc.result and exc.result.segments:
            return exc.result, True
        return None, True


def _timed(result, duration):
    """Keep only usable, non-empty spans in this part. A model can report a time just beyond the audio."""
    lines = []
    for start, end, text in result.segments:
        text = text.replace("\x00", "").strip()
        if not text or not isfinite(start) or not isfinite(end):
            continue
        start, end = max(0, start), min(duration, end)
        if round(end * 1000) > round(start * 1000):
            lines.append((start, end, text))
    return lines


@transaction.atomic
def _save(job, lines, language, elapsed_ms, total, last):
    inv, source = _source(job, lock=True)
    with scope.verified_stream(source, recent=True):
        offset = job.done_ms
        settled = offset + elapsed_ms
        if settled > MAX_MOMENT or (settled <= offset and not last):
            raise media_sound.SoundError("Transcription requires a readable recording of up to 48 hours.")
        rows = [TranscriptLine(transcription_id=job.pk, number=job.line_count + i,
                               start=offset + round(a * 1000), end=offset + round(b * 1000),
                               text=text, language=language)
                for i, (a, b, text) in enumerate(lines, 1)]
        changes = {"done_ms": settled, "line_count": job.line_count + len(rows),
                   "total_ms": settled if last else max(settled, total) if total else None,
                   "detected": job.detected or (language if rows else ""),
                   "state": State.DONE if last else State.RUNNING, "updated_at": timezone.now()}
        if not _current(job).update(**changes):
            raise _Gone
        TranscriptLine.objects.bulk_create(rows)
        notify_readings(inv, job.requested_by, source, [(row.text, {"transcript_line": row.pk}) for row in rows])
    for field, value in changes.items():
        setattr(job, field, value)


def _work(job, seconds_per_part):
    began = monotonic()
    deadline = began + HARD_SECONDS
    reading = job.transcription
    name = reading.model_name
    _, source = _source(job)
    if not speech_models.installed(name) or reading.revision != speech_models.MODELS[name].revision:
        raise speech_engine.EngineUnavailable("Download the same speech model to continue this transcript.")
    with scope.verified_stream(source, recent=True) as recording, read_sound(recording, deadline) as (seconds, parts):
        if seconds > MAX_MOMENT / 1000:
            raise media_sound.SoundError("Transcription supports recordings of up to 48 hours.")
        total = round(seconds * 1000) if seconds > 0 else None
        if total and not job.total_ms:
            _current(job).update(total_ms=total)
        while True:
            _source(job)
            sound, duration, last = parts.part(job.done_ms / 1000, seconds_per_part)
            if sound is None:
                _save(job, [], "", 0, total, True)
                return
            # A missing or incorrect container duration must not put a line beyond the player limit.
            if job.done_ms + round(duration * 1000) > MAX_MOMENT:
                raise media_sound.SoundError("Transcription supports recordings of up to 48 hours.")
            _source(job)
            result, cut = _heard(job, sound, deadline)
            if result is None:
                break
            lines = _timed(result, duration)
            if cut:
                if not lines:
                    raise speech_engine.SpeechError("The engine returned no usable timings. Try a smaller model.")
                advance, last = lines[-1][1], False
            else:
                # The shared reader normally uses ten-minute parts. Keep its overlap short in a one-minute part.
                advance = duration if last else media_sound.next_start(lines, duration, near_s=min(8, duration / 4))
            _save(job, lines, result.language[:8], round(advance * 1000), total, last)
            if last:
                return
            if cut or monotonic() - began >= JOB_SECONDS:
                break
    # Keep a slow machine on smaller parts. A hard timeout also shrinks the re-delivered task below.
    if monotonic() - began > HARD_SECONDS / 2:
        seconds_per_part = max(MIN_PART_SECONDS, seconds_per_part // 2)
    attempts = 0 if job.done_ms > job.queued_ms else job.attempts
    # The ORM queue uses this database. If enqueueing fails, the previous delivery can still resume.
    with transaction.atomic():
        if _current(job).update(queued_ms=job.done_ms, attempts=attempts, updated_at=timezone.now()):
            enqueue(job.pk, job.run, job.done_ms, seconds_per_part)


def transcribe(reading_id, run, offset, seconds=PART_SECONDS):
    """Django Q entry point. Re-delivery of an already settled part or a superseded run does nothing."""
    job = TranscriptionJob.objects.select_related("transcription", "requested_by").filter(
        pk=reading_id, run=run, queued_ms=offset, state=State.RUNNING).first()
    if not job:
        return
    # Claim before entering the native decoder. Even a killed process leaves a bounded retry count.
    if job.attempts >= MAX_ATTEMPTS:
        _current(job).update(state=State.FAILED, updated_at=timezone.now(),
                             error="Transcription repeatedly timed out. Try again when the computer is less busy.")
        return
    if not _current(job).update(attempts=job.attempts + 1, updated_at=timezone.now()):
        return
    seconds = max(MIN_PART_SECONDS, seconds // (2 ** job.attempts))
    job.attempts += 1
    try:
        _work(job, seconds)
    except _Gone:
        _current(job).update(state=State.STOPPED, updated_at=timezone.now())
        return
    except scope.SourceUnavailable:
        error = "The preserved recording could not be verified. Check the evidence vault."
    except (media_sound.SoundError, speech_engine.EngineUnavailable, speech_engine.SpeechError) as exc:
        error = str(exc)
    except (OSError, ValueError, OverflowError):
        error = "This recording could not be read. Check the audio track and try again."
    else:
        return
    _current(job).update(state=State.FAILED, error=error[:240], updated_at=timezone.now())
