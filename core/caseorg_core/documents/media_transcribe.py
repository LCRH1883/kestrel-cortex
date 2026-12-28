"""Transcribing an audio or video evidence item with the speech model on this machine (plan CF8).

The engine, the installed speech models and the language code check are the ones chat voice notes use
(``chats.services.speech_engine``, ``speech_models``, ``transcripts.language_code``). One run covers one version: the
review policy is asked with the destination ``local_ai`` when the run is started and again before the recording is
read, the recording is read from the vault and its sha256 checked, and the result is saved as a ``candidate``
``MediaTranscript`` with timed words where the engine gives them. Sound never leaves the machine.

A long recording is heard in parts. One task hears as many as fit in its time, keeps the words in the job
(``partial``, ``done_s``) and queues the next task, so other work gets its turn between them. The last line near the end
of a part may be cut off or made up, so the next part begins with that line (``next_start``). The transcript is saved when the recording is finished. A
run that was stopped, or failed, is taken up where it was by the next start with the same model and language.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.review import policy

from . import media_sound, scope, volumes
from .media_sound import NEAR_S, next_start  # noqa: F401 - retained at this import path too
from .models import DocumentVersion, MediaTranscript, MediaTranscriptJob

log = logging.getLogger(__name__)

TASK = "caseorg_core.documents.media_transcribe.run"
TASK_TIMEOUT_S = 600
MEDIA_KINDS = (DocumentVersion.Kind.AUDIO, DocumentVersion.Kind.VIDEO)
HARD_S = TASK_TIMEOUT_S - 60  # a part still going on then is stopped, and what it heard is kept
BUDGET_S = 300  # no new part is begun after this
PART_S = 600  # seconds of the recording in one part
CHECK_EVERY_S = 5
STALE = timedelta(minutes=25)  # longer than a task may take, and than the queue waits to try it again
CHUNK = 1024 * 1024
clock = time.monotonic
ACTIVE = (MediaTranscriptJob.Status.QUEUED, MediaTranscriptJob.Status.RUNNING)
Status = MediaTranscriptJob.Status


class TranscribeError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class NotAllowed(TranscribeError):
    """The recording may no longer be read: nothing heard so far is kept."""


def _speech():
    from caseorg_core.chats.services import speech_engine, speech_models, transcripts

    return speech_engine, speech_models, transcripts


def _allowed(user, proceeding, version) -> tuple[bool, str]:
    decision = policy.decide(user, proceeding, version=version, destination=policy.LOCAL_AI)
    return decision.allowed, decision.reason_code.replace("_", " ")


def latest(version: DocumentVersion) -> MediaTranscript | None:
    """The transcript to show: the newest that was not rejected."""
    return (MediaTranscript.objects.filter(version=version).exclude(status=MediaTranscript.Status.REJECTED)
            .order_by("-id").first())


def current_job(version: DocumentVersion, proceeding) -> MediaTranscriptJob | None:
    return MediaTranscriptJob.objects.filter(version=version, proceeding=proceeding).defer("partial").order_by("-id").first()


def _retire_stale(version: DocumentVersion) -> None:
    """A run whose worker died stops counting as going on."""
    old = timezone.now() - STALE
    MediaTranscriptJob.objects.filter(version=version, status=Status.RUNNING).filter(
        Q(heartbeat_at__lt=old) | Q(heartbeat_at__isnull=True, created_at__lt=old)).update(
        status=Status.FAILED, finished_at=timezone.now(), error="The run stopped responding. Start again to go on.")


def start(*, proceeding, version: DocumentVersion, user, language: str = "", model: str | None = None
          ) -> MediaTranscriptJob:
    speech_engine, speech_models, transcripts = _speech()
    if version.kind not in MEDIA_KINDS:
        raise TranscribeError("Only audio and video recordings can be transcribed.")
    try:
        language = transcripts.language_code(language)
    except transcripts.TranscriptError as exc:
        raise TranscribeError(str(exc)) from exc
    engine = speech_engine.engine
    if not engine.available():
        raise TranscribeError("The speech-to-text engine is not installed on this installation.", 409)
    try:
        row, _ = speech_models.ready(model)
    except speech_models.ModelError as exc:
        raise TranscribeError(str(exc), 409) from exc
    ok, why = _allowed(user, proceeding, version)
    if not ok:
        raise TranscribeError(f"This recording can't be given to a local model ({why}).", 403)
    with transaction.atomic():
        DocumentVersion.objects.select_for_update().filter(pk=version.pk).first()
        _retire_stale(version)
        if MediaTranscriptJob.objects.filter(version=version, status__in=ACTIVE).exists():
            raise TranscribeError("A transcript of this recording is already being made.", 409)
        before = (MediaTranscriptJob.objects.filter(version=version, proceeding=proceeding, model_sha256=row.sha256,
                                                    language=language, engine=engine.name).order_by("-id").first())
        kept = before if before is not None and before.status == Status.FAILED and before.partial else None
        job = MediaTranscriptJob.objects.create(
            job_id=str(uuid.uuid4()), version=version, proceeding=proceeding, language=language,
            engine=engine.name, model_name=row.name, model_sha256=row.sha256, requested_by=user,
            **({"partial": kept.partial, "done_s": kept.done_s, "total_s": kept.total_s} if kept else {}))
        if kept:
            MediaTranscriptJob.objects.filter(id=kept.id).update(partial=None)
        _queue(job.job_id)
    return job


def _queue(job_id: str, *next_part: float) -> None:
    transaction.on_commit(lambda: async_task(TASK, job_id, *next_part, timeout=TASK_TIMEOUT_S,
                                             task_name=f"media-transcribe-{job_id}-{int(time.time())}"))


def cancel(version: DocumentVersion, proceeding) -> None:
    """Stop the run. A part being heard ends within seconds and is dropped; the parts before it are kept."""
    if not MediaTranscriptJob.objects.filter(version=version, proceeding=proceeding, status__in=ACTIVE).update(
            status=Status.FAILED, error="Stopped.", finished_at=timezone.now()):
        raise TranscribeError("No transcript of this recording is being made.", 409)


def _finish(job: MediaTranscriptJob, status: str, error: str = "", **more) -> None:
    MediaTranscriptJob.objects.filter(id=job.id, status__in=ACTIVE).update(
        status=status, error=error[:2000], finished_at=timezone.now(), **more)


def run(job_id: str, after_s: float | None = None) -> None:
    """Worker task. Only a queued run starts, and a next part (``after_s``: where it begins) only when the run is
    exactly there, so a repeated task does nothing."""
    job = (MediaTranscriptJob.objects.select_related("version__blob", "proceeding", "requested_by")
           .filter(job_id=job_id).first())
    if job is None:
        return
    going = {"status": Status.RUNNING, "done_s": after_s} if after_s is not None else {"status": Status.QUEUED}
    if not MediaTranscriptJob.objects.filter(id=job.id, **going).update(status=Status.RUNNING, heartbeat_at=timezone.now()):
        return
    speech_engine, speech_models, _ = _speech()
    try:
        _work(job)
    except NotAllowed as exc:
        _finish(job, Status.FAILED, str(exc), partial=None, done_s=0)
    except TranscribeError as exc:
        _finish(job, Status.FAILED, str(exc))
    except (speech_models.ModelError, speech_engine.EngineUnavailable, speech_engine.SpeechError) as exc:
        _finish(job, Status.FAILED, str(exc))
    except media_sound.SoundError:
        _finish(job, Status.FAILED, "No sound could be read from this file.")
    except Exception:  # noqa: BLE001 - the run must end in a recorded state
        log.exception("Media transcription job %s failed", job_id)
        _finish(job, Status.FAILED, "The run stopped unexpectedly.")


def _open(version: DocumentVersion):
    """The recording opened to read, checked against the vault's sha256."""
    try:
        path = version.blob.path
    except volumes.VolumeOffline as exc:
        raise TranscribeError("The recording is on an evidence drive that is not connected.") from exc
    digest = hashlib.sha256()
    try:
        f = open(path, "rb")  # noqa: SIM115 - returned open
    except OSError as exc:
        raise TranscribeError("The stored recording can't be read.") from exc
    try:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
        if digest.hexdigest() != version.blob.sha256:
            raise TranscribeError("The stored recording is not the one that was received.")
        f.seek(0)
    except OSError as exc:
        f.close()
        raise TranscribeError("The stored recording can't be read.") from exc
    except TranscribeError:
        f.close()
        raise
    return f


def segments_with_words(result) -> list[list]:
    """[[start, end, text, [[start, end, word], ...]]]: the engine's words for each segment, when it gave them."""
    words = list(result.words or [])
    out = []
    for i, (a, b, text) in enumerate(result.segments):
        timed = words[i] if i < len(words) else []
        out.append([float(a), float(b), str(text), [[float(s), float(e), str(w)] for s, e, w in timed]])
    return out


def _at(segments: list[list], start: float) -> list[list]:
    """The lines of a part in the time of the whole recording."""
    return [[round(a + start, 2), round(b + start, 2), text, [[round(s + start, 2), round(e + start, 2), w] for s, e, w in words]]
            for a, b, text, words in segments]


def _check(job: MediaTranscriptJob) -> None:
    """Asked before every part: a review changed since the run was started takes effect at once."""
    seen = scope.all_visible_versions(job.proceeding).filter(pk=job.version_id).exists()
    ok, why = _allowed(job.requested_by, job.proceeding, job.version) if seen else (False, "not available")
    if not ok:
        raise NotAllowed(f"This recording can't be given to a local model any more ({why}).")


def _work(job: MediaTranscriptJob) -> None:
    _, speech_models, _ = _speech()
    began = clock()
    row, folder = speech_models.ready(job.model_name)
    if row.sha256 != job.model_sha256:
        raise TranscribeError(f"The speech model {job.model_name} changed since this run was started.")
    _check(job)
    with _open(job.version) as recording:
        if job.total_s is None:
            job.total_s = media_sound.length(recording)
        parts = media_sound.Parts(recording)
        first = True
        while True:
            if not first:
                _check(job)
            ended = _part(job, parts, folder, began, first)
            if ended is None:  # stopped meanwhile
                return
            if ended:
                return _save(job)
            if clock() - began > BUDGET_S:
                return _queue(job.job_id, job.done_s)
            first = False


def _part(job: MediaTranscriptJob, parts: media_sound.Parts, folder, began: float, first: bool) -> bool | None:
    """Hear one part and keep its words. True: the recording ends here. None: the run was stopped."""
    speech_engine, _, _ = _speech()
    start = job.done_s
    heard = job.partial or {"language": "", "probability": None, "segments": []}
    sound, length, last = parts.part(start, PART_S)
    if sound is None:
        return True
    checked = {"at": clock(), "stopped": False}

    def should_stop() -> bool:
        now = clock()
        if now - checked["at"] >= CHECK_EVERY_S:
            checked["at"] = now
            checked["stopped"] = not MediaTranscriptJob.objects.filter(id=job.id, status=Status.RUNNING).update(
                heartbeat_at=timezone.now())
        return checked["stopped"] or now - began > HARD_S

    cut = False
    try:
        result = speech_engine.engine.transcribe(sound, model_dir=folder, words=True, should_stop=should_stop,
                                                 language=job.language or heard["language"] or None)
    except speech_engine.Stopped as exc:
        if checked["stopped"]:
            return None
        result, cut = exc.result, True
    lines = segments_with_words(result) if result else []
    if cut:
        last = False
        if not lines:
            if first:  # a whole task was not enough for one line
                raise TranscribeError("This computer is too slow for this speech model. Try a smaller speech model.")
            return False  # it began late in this task: the next one has all its time
        end = lines[-1][1]
    else:
        end = length if last else next_start(lines, length)
    if lines and not heard["language"]:
        heard = {**heard, "language": (result.language or "")[:35], "probability": result.language_probability}
    heard = {**heard, "segments": heard["segments"] + _at(lines, start)}
    done = round(start + end, 2)
    if not MediaTranscriptJob.objects.filter(id=job.id, status=Status.RUNNING, done_s=start).update(
            partial=heard, done_s=done, total_s=max(job.total_s or 0, done), heartbeat_at=timezone.now()):
        return None
    job.partial, job.done_s, job.total_s = heard, done, max(job.total_s or 0, done)
    return last


def _save(job: MediaTranscriptJob) -> None:
    speech_engine, _, _ = _speech()
    heard = job.partial or {"language": "", "probability": None, "segments": []}
    text = " ".join(line[2] for line in heard["segments"] if line[2])
    with transaction.atomic():
        MediaTranscript.objects.get_or_create(
            version=job.version, model_sha256=job.model_sha256, asked_language=job.language,
            defaults={"audio_sha256": job.version.blob.sha256, "language": (job.language or heard["language"])[:35],
                      "language_probability": None if job.language else heard["probability"], "text": text,
                      "machine_text": text, "segments": heard["segments"], "duration_s": job.done_s,
                      "engine": speech_engine.engine.name, "model_name": job.model_name, "job_id": job.job_id})
        _finish(job, Status.DONE, partial=None)


def payload(proceeding, version: DocumentVersion) -> dict:
    speech_engine, _, _ = _speech()
    t = latest(version)
    job = current_job(version, proceeding)
    return {
        "engine_available": speech_engine.engine.available(),
        "job": None if job is None else {"job_id": job.job_id, "status": job.status,
                                          "status_label": job.get_status_display(), "error": job.error,
                                          "model": job.model_name, "done_s": job.done_s, "total_s": job.total_s},
        "transcript": None if t is None else {
            "id": t.id, "status": t.status, "status_label": t.get_status_display(), "language": t.language,
            "text": t.text, "segments": t.segments, "duration_s": t.duration_s, "engine": t.engine,
            "model_name": t.model_name, "created_at": t.created_at, "word_edits": t.word_edits or {},
            "checked_by": t.checked_by.get_username() if t.checked_by_id else "", "checked_at": t.checked_at},
    }


# --------------------------------------------------------------------------- checking and correcting

MAX_WORD = 100


def _segment_words(segment) -> list[str]:
    """A segment's words: the engine's timed words, or its text split on spaces (as the reader shows them)."""
    words = segment[3] if len(segment) > 3 and segment[3] else None
    return [str(w[2]) for w in words] if words else str(segment[2]).split()


def shown_text(t: MediaTranscript) -> str:
    """The transcript with the corrections applied; what the model heard when there are none."""
    edits = t.word_edits or {}
    if not edits:
        return t.machine_text
    out = []
    for s, segment in enumerate(t.segments or []):
        words = [edits.get(f"{s}:{w}", word) for w, word in enumerate(_segment_words(segment))]
        out.append(" ".join(words))
    return " ".join(x for x in out if x)


def set_checked(t: MediaTranscript, user, checked: bool) -> MediaTranscript:
    t.status = MediaTranscript.Status.CHECKED if checked else MediaTranscript.Status.CANDIDATE
    t.checked_by = user if checked else None
    t.checked_at = timezone.now() if checked else None
    t.save(update_fields=["status", "checked_by", "checked_at", "updated_at"])
    return t


def edit_word(t: MediaTranscript, segment: int, word: int, text: str) -> MediaTranscript:
    """Correct one word (a blank text puts back the word that was heard). ``segments`` is never changed."""
    segments = t.segments or []
    if not 0 <= segment < len(segments) or not 0 <= word < len(_segment_words(segments[segment])):
        raise TranscribeError("That word is not in the transcript.")
    text = " ".join((text or "").split())
    if len(text) > MAX_WORD:
        raise TranscribeError(f"Keep a correction under {MAX_WORD} characters.")
    edits = dict(t.word_edits or {})
    key = f"{segment}:{word}"
    if text and text != _segment_words(segments[segment])[word]:
        edits[key] = text
    else:
        edits.pop(key, None)
    t.word_edits = edits
    t.text = shown_text(t)
    t.save(update_fields=["word_edits", "text", "updated_at"])
    return t
