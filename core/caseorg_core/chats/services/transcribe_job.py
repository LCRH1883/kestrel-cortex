"""Transcribing the voice notes of a chat with the speech model on this machine (plan C7f).

A run covers the chat's voice notes (and its videos only when asked, or exactly the files chosen) that have no
transcript yet, one file at a time. Each file is read from the stored export as a stream (``media_files``), its
sha256 is checked against the one that was listed, and the engine's text is saved as a ``candidate`` with the model's
name and sha256. A file that can't be reached (a damaged zip member, a drive that is not connected) or can't be
decoded is skipped and listed on the run; the rest goes on.

The review policy is asked again before every file, with the destination ``local_ai``: the sound is only ever given to
the model on this machine. The run checks its stop flag between files and while a file is being worked on, and
starting again only does what is still missing, so a stopped or failed run loses nothing. A long chat is worked
through in several queue tasks, each within the queue's time limit.
"""

from __future__ import annotations

import hashlib
import logging
import tempfile
import time
import uuid
import zipfile
import zlib
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from ..models import ChatMediaFile, ChatSource, ChatTranscript, TranscriptJob
from . import media_files, speech_engine, speech_models, transcripts, translations, visible
from .transcripts import TranscriptError

log = logging.getLogger(__name__)

TASK = "caseorg_core.chats.services.transcribe_job.run"
TASK_TIMEOUT_S = 600  # the queue's limit for one task
BUDGET_S = 240  # no new file after this long in one task; the rest goes to a follow-up task
HARD_S = 540  # a file still being worked on this long into a task is put down
CHECK_EVERY_S = 3.0
STALE = timedelta(seconds=TASK_TIMEOUT_S + 120)
MAX_AUDIO_BYTES = 2 * 1024 * 1024 * 1024
SPOOL_BYTES = 64 * 1024 * 1024  # a voice note is held in memory; a large video in a private unnamed temp file
CHUNK = 1024 * 1024
MAX_PROBLEMS = 500
MAX_CHOSEN = 500
DESTINATION = "local_ai"
UNREADABLE = "The stored file can't be read. If it is on an evidence drive, connect the drive and start again."
Kind, Status = ChatMediaFile.Kind, TranscriptJob.Status
clock = time.monotonic


class _Skip(Exception):
    """This file is left out; the message is the reason listed for the user."""


def _queue(job_id: str, follow_up: bool = False) -> None:
    transaction.on_commit(lambda: async_task(TASK, job_id, follow_up, timeout=TASK_TIMEOUT_S,
                                             task_name=f"chat-transcribe-{job_id}-{int(time.time())}"))


def _chosen(proceeding, source: ChatSource, media_ids: list[int], include_video: bool) -> list[ChatMediaFile]:
    """The files a run covers: exactly those chosen, else every voice note (and video, when asked)."""
    if not media_ids:
        return list(transcripts.files(proceeding, source, include_video))
    rows = list(visible.media(proceeding).filter(source=source, id__in=media_ids).order_by("name", "id"))
    if len(rows) != len(set(media_ids)):
        raise TranscriptError("No such file in this chat.", 404)
    if any(m.kind not in (Kind.AUDIO, Kind.VIDEO) for m in rows):
        raise TranscriptError("Only voice notes, other sound files and videos can be transcribed.")
    return rows


def _load(job: TranscriptJob) -> tuple[list[ChatMediaFile], list[ChatMediaFile]]:
    """(the files the run covers, those still to do). A file listed as a problem is not tried again in this run."""
    chosen = _chosen(job.proceeding, job.source, job.media_ids, job.include_video)
    have = transcripts.by_file(m.id for m in chosen)
    skipped = {p.get("media") for p in job.problems}
    todo = [m for m in chosen if m.id not in skipped
            and not transcripts.covered(have.get(m.id, []), job.model_sha256, job.language, job.again)]
    return chosen, todo


def _retire_stale(source: ChatSource) -> None:
    old = timezone.now() - STALE
    for job in source.transcript_jobs.filter(status=Status.RUNNING):
        if (job.heartbeat_at or job.created_at) < old:
            _finish(job, Status.FAILED, "The run stopped responding. Transcripts already saved are kept.")


def start(*, proceeding, source: ChatSource, user, media_ids: list[int] | None = None, include_video: bool = False,
          language: str = "", model: str | None = None, again: bool = False) -> TranscriptJob:
    media_ids = list(dict.fromkeys(media_ids or []))
    if len(media_ids) > MAX_CHOSEN:
        raise TranscriptError(f"Choose at most {MAX_CHOSEN} files, or transcribe the whole chat.")
    language = transcripts.language_code(language)
    engine = speech_engine.engine
    if not engine.available():
        raise TranscriptError("The speech-to-text engine is not installed on this installation.")
    try:
        row, _ = speech_models.ready(model)
    except speech_models.ModelError as exc:
        raise TranscriptError(str(exc), 409 if exc.status == 400 else exc.status) from exc
    ok, why = translations.allowed(user, proceeding, source, DESTINATION)
    if not ok:
        raise TranscriptError(f"This chat's sound can't be given to a local model ({why}).", 403)
    _retire_stale(source)
    if source.transcript_jobs.filter(status__in=transcripts.ACTIVE_JOB).exists():
        raise TranscriptError("A transcription run for this chat is already going.", 409)
    job = TranscriptJob(job_id=str(uuid.uuid4()), source=source, proceeding=proceeding, media_ids=media_ids,
                        include_video=include_video, again=again, language=language, engine=engine.name,
                        model_name=row.name, model_sha256=row.sha256, requested_by=user)
    chosen, todo = _load(job)
    if not todo:
        why = ("the chosen files already have a transcript by this model." if media_ids else
               "every voice note already has a transcript." if chosen else "this chat has no voice notes.")
        raise TranscriptError(f"Nothing to do: {why}")
    job.total, job.done = len(chosen), len(chosen) - len(todo)
    job.save()
    _queue(job.job_id)
    return job


def cancel(proceeding, source: ChatSource) -> TranscriptJob:
    """Ask the run to stop. A queued run stops now; a running one within a few seconds, keeping what it saved."""
    _retire_stale(source)
    job = source.transcript_jobs.filter(proceeding=proceeding, status__in=transcripts.ACTIVE_JOB).first()
    if job is None:
        raise TranscriptError("No transcription run is going for this chat.", 409)
    TranscriptJob.objects.filter(id=job.id).update(cancel_requested=True)
    TranscriptJob.objects.filter(id=job.id, status=Status.QUEUED).update(status=Status.CANCELLED,
                                                                        finished_at=timezone.now())
    job.refresh_from_db()
    return job


def _finish(job: TranscriptJob, status: str, error: str = "") -> None:
    TranscriptJob.objects.filter(id=job.id).update(status=status, error=error[:2000], finished_at=timezone.now())


def run(job_id: str, follow_up: bool = False, budget_s: float = BUDGET_S) -> None:
    """Worker task. Only a queued run starts (a follow-up task only continues a running one), so a repeated task
    does nothing."""
    job = (TranscriptJob.objects.select_related("source__version__blob", "proceeding", "requested_by")
           .filter(job_id=job_id).first())
    if job is None:
        return
    if follow_up:
        if job.status != Status.RUNNING:
            return
    elif not TranscriptJob.objects.filter(id=job.id, status=Status.QUEUED).update(status=Status.RUNNING,
                                                                                 heartbeat_at=timezone.now()):
        return
    try:
        _work(job, budget_s)
    except (TranscriptError, speech_models.ModelError, speech_engine.EngineUnavailable) as exc:
        _finish(job, Status.FAILED, f"{exc} Transcripts already saved are kept; start again to go on.")
    except Exception:  # noqa: BLE001 - the run must end in a recorded state
        log.exception("Chat transcription job %s failed", job_id)
        _finish(job, Status.FAILED, "The run stopped unexpectedly. Transcripts already saved are kept.")


def _cancelled(job: TranscriptJob) -> bool:
    return TranscriptJob.objects.filter(id=job.id, cancel_requested=True).exists()


def _work(job: TranscriptJob, budget_s: float) -> None:
    engine = speech_engine.engine
    row, folder = speech_models.ready(job.model_name)
    if row.sha256 != job.model_sha256:
        raise TranscriptError(f"The speech model {job.model_name} changed since this run was started.")
    began, first = clock(), True
    problems = list(job.problems)
    while True:
        chosen, todo = _load(job)
        TranscriptJob.objects.filter(id=job.id).update(done=len(chosen) - len(todo) - _unsolved(chosen, problems),
                                                       total=len(chosen), problems=problems,
                                                       heartbeat_at=timezone.now())
        if not todo:
            return _finish(job, Status.DONE)
        if _cancelled(job):
            return _finish(job, Status.CANCELLED)
        if not first and clock() - began > budget_s:
            return _queue_follow_up(job)
        ok, why = translations.allowed(job.requested_by, job.proceeding, job.source, DESTINATION)
        if not ok:  # asked before every file: a review changed since the run was started takes effect at once
            raise TranscriptError(f"This chat's sound can't be given to a local model any more ({why}).")
        media = todo[0]
        try:
            _one(job, engine, folder, media, began)
        except _Skip as exc:
            problems = (problems + [{"media": media.id, "name": media.name, "reason": str(exc)}])[:MAX_PROBLEMS]
            job.problems = problems
        except speech_engine.Stopped:
            if _cancelled(job):
                return _finish(job, Status.CANCELLED)
            if not first:  # it began late in this task: it gets a task to itself
                return _queue_follow_up(job)
            problems = (problems + [{"media": media.id, "name": media.name, "reason":
                                     "It is too long to transcribe in one run on this computer."}])[:MAX_PROBLEMS]
            job.problems = problems
            TranscriptJob.objects.filter(id=job.id).update(problems=problems)
            return _queue_follow_up(job)
        first = False


def _unsolved(chosen: list[ChatMediaFile], problems: list[dict]) -> int:
    """Files of this run listed as a problem (they are neither done nor still to do)."""
    ids = {m.id for m in chosen}
    return len({p.get("media") for p in problems} & ids)


def _queue_follow_up(job: TranscriptJob) -> None:
    with transaction.atomic():
        _queue(job.job_id, follow_up=True)


def _tmp_dir() -> str | None:
    configured = getattr(settings, "FILE_UPLOAD_TEMP_DIR", None)
    if not configured:
        return None
    try:
        Path(configured).mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return str(configured)


def _read(media: ChatMediaFile):
    """The file's bytes as a seekable stream, checked against the sha256 that was listed. Nothing is written
    under the file's name: a large file goes to an unnamed temp file in the private spool folder."""
    if media.size > MAX_AUDIO_BYTES:
        raise _Skip(f"It is too large to transcribe ({media.size // (1024 * 1024)} MB).")
    spool = tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES, dir=_tmp_dir())  # noqa: SIM115 - returned open
    digest = hashlib.sha256()
    try:
        with media_files.opened(media) as f:
            while chunk := f.read(CHUNK):
                digest.update(chunk)
                spool.write(chunk)
    except media_files.MediaError as exc:
        spool.close()
        raise _Skip(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - whatever keeps the file out of reach, the run goes on without it
        spool.close()
        plain = isinstance(exc, (OSError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError)) or not str(exc)
        raise _Skip(UNREADABLE if plain else f"The stored file can't be read: {str(exc)[:200]}") from exc
    if digest.hexdigest() != media.sha256:
        spool.close()
        raise _Skip("The file read from the export is not the one that was listed.")
    spool.seek(0)
    return spool


def _one(job: TranscriptJob, engine, folder: Path, media: ChatMediaFile, began: float) -> None:
    state = {"at": clock()}

    def should_stop() -> bool:
        now = clock()
        if now - began > HARD_S:
            return True
        if now - state["at"] < CHECK_EVERY_S:
            return False
        state["at"] = now
        TranscriptJob.objects.filter(id=job.id).update(heartbeat_at=timezone.now())
        return _cancelled(job)

    audio = _read(media)
    try:
        result = engine.transcribe(audio, model_dir=folder, language=job.language or None, should_stop=should_stop)
    except speech_engine.SpeechError as exc:
        raise _Skip(str(exc)) from exc
    finally:
        audio.close()
    segments = [[float(a), float(b), str(t)] for a, b, t in result.segments]
    # Someone may have started the same file meanwhile: the first transcript by this model stays.
    ChatTranscript.objects.get_or_create(
        media=media, model_sha256=job.model_sha256, asked_language=job.language,
        defaults={"audio_sha256": media.sha256, "language": (job.language or result.language or "")[:35],
                  "language_probability": result.language_probability, "text": result.text,
                  "machine_text": result.text, "segments": segments, "duration_s": result.duration,
                  "engine": engine.name, "model_name": job.model_name, "job_id": job.job_id})
