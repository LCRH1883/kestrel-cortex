"""Transcripts of a chat's voice notes: which files can have one, which one is shown, correcting and reviewing.

A transcript belongs to a file of the chat (``ChatMediaFile``), never to a message: it is shown under the voice note
as a transcript and is never part of the message's text, so the comparison of two chats and the message search do
not see it. A file can have more than one (another model, a language set by hand); the newest that was not rejected
is the one shown. Nothing here edits a message, the file or the machine's text: a correction is kept beside it, and
every correction and decision is written to ``TranscriptReview``.
"""

from __future__ import annotations

import re
from collections import defaultdict

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from ..models import ChatMediaFile, ChatMediaLink, ChatSource, ChatTranscript, TranscriptJob, TranscriptReview
from . import media_links, speech_engine, speech_models, visible

LANGUAGE_RE = re.compile(r"^[a-z]{2,3}$")
Kind, Status = ChatMediaFile.Kind, ChatTranscript.Status
ACTIVE_JOB = (TranscriptJob.Status.QUEUED, TranscriptJob.Status.RUNNING)
MAX_TEXT = 200_000
SNIPPET = 160


class TranscriptError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def language_code(raw: str | None) -> str:
    """'' (detect) or a lower-case language code such as ko or en."""
    code = (raw or "").strip().lower()
    if code and not LANGUAGE_RE.match(code):
        raise TranscriptError("Give the language as a code such as en or ko, or leave it empty to detect it.")
    return code


def files(proceeding, source: ChatSource, include_video: bool = False):
    """The files of a chat that can be transcribed: voice notes and other sound, and videos only when asked."""
    kinds = [Kind.AUDIO, Kind.VIDEO] if include_video else [Kind.AUDIO]
    return visible.media(proceeding).filter(source=source, kind__in=kinds).order_by("name", "id")


def by_file(media_ids) -> dict[int, list[ChatTranscript]]:
    out: dict[int, list[ChatTranscript]] = defaultdict(list)
    for t in ChatTranscript.objects.filter(media_id__in=list(media_ids)).select_related("decided_by").order_by("-id"):
        out[t.media_id].append(t)
    return out


def pick(rows: list[ChatTranscript]) -> ChatTranscript | None:
    """The transcript shown for a file: the newest that was not rejected, else the newest."""
    return next((t for t in rows if t.status != Status.REJECTED), rows[0] if rows else None)


def covered(rows: list[ChatTranscript], model_sha256: str, language: str, again: bool = False) -> bool:
    """Whether a run with this model and language has nothing to do for a file with these transcripts.

    A file is done when it has a transcript that was not rejected, or when this very model (with this language
    setting) already wrote one: asking the same model again would only write the same text. ``again`` asks for this
    model's own transcript whatever others exist."""
    same = any(t.model_sha256 == model_sha256 and t.asked_language == language for t in rows)
    return same if again else same or any(t.status != Status.REJECTED for t in rows)


def transcript_out(t: ChatTranscript, others: int = 0) -> dict:
    return {
        "id": t.id, "media": t.media_id, "status": t.status, "status_label": t.get_status_display(),
        "language": t.language, "language_set": bool(t.asked_language), "text": t.text,
        "machine_text": t.machine_text, "corrected": t.text != t.machine_text, "segments": t.segments,
        "duration_s": t.duration_s, "engine": t.engine, "model": t.model_name, "model_sha256": t.model_sha256,
        "audio_sha256": t.audio_sha256, "decided_by": t.decided_by.get_username() if t.decided_by_id else None,
        "decided_at": t.decided_at, "created_at": t.created_at, "updated_at": t.updated_at, "others": others,
    }


def job_out(job: TranscriptJob | None) -> dict | None:
    if job is None:
        return None
    problems = job.problems
    if problems:
        ids = visible.media(job.proceeding).filter(source=job.source).values_list("id", flat=True)
        allowed = set(ids)
        problems = [p for p in problems if p.get("media") in allowed]
    return {"job_id": job.job_id, "status": job.status, "status_label": job.get_status_display(), "done": job.done,
            "total": job.total, "cancel_requested": job.cancel_requested, "model": job.model_name,
            "include_video": job.include_video, "language": job.language, "problems": problems,
            "error": job.error, "created_at": job.created_at, "finished_at": job.finished_at}


def listing(proceeding, source: ChatSource) -> dict:
    """Everything the chat view needs: the transcript shown for each file, what is still missing, the newest run."""
    all_files = list(files(proceeding, source, include_video=True).values_list("id", "kind"))
    rows = by_file(i for i, _ in all_files)
    model = speech_models.default_model()
    sha = model.sha256 if model else ""
    missing = {Kind.AUDIO: 0, Kind.VIDEO: 0}
    for media_id, kind in all_files:
        if not covered(rows.get(media_id, []), sha, ""):
            missing[kind] += 1
    shown = [(pick(r), len(r) - 1) for r in rows.values()]
    counts = {s: sum(1 for t, _ in shown if t.status == s) for s in Status.values}
    return {
        "engine": {"name": speech_engine.engine.name, "available": speech_engine.engine.available()},
        "model": model.name if model else None,
        "counts": {"voice_notes": sum(1 for _, k in all_files if k == Kind.AUDIO),
                   "videos": sum(1 for _, k in all_files if k == Kind.VIDEO),
                   "voice_missing": missing[Kind.AUDIO], "video_missing": missing[Kind.VIDEO], **counts},
        "transcripts": [transcript_out(t, others) for t, others in sorted(shown, key=lambda x: x[0].media_id)],
        "job": job_out(source.transcript_jobs.filter(proceeding=proceeding).first()),
    }


def detail(t: ChatTranscript) -> dict:
    reviews = [{"id": r.id, "old_status": r.old_status, "status": r.status,
                "status_label": r.get_status_display(), "old_text": r.old_text, "new_text": r.new_text,
                "decided_by": r.decided_by.get_username() if r.decided_by_id else None, "created_at": r.created_at}
               for r in t.reviews.select_related("decided_by")]
    others = ChatTranscript.objects.filter(media_id=t.media_id).exclude(id=t.id).count()
    return {**transcript_out(t, others), "reviews": reviews}


# ------------------------------------------------------------------ correcting and deciding


def _log(t: ChatTranscript, old_status: str, old_text: str, user) -> None:
    TranscriptReview(transcript=t, old_status=old_status, status=t.status, old_text=old_text, new_text=t.text,
                     decided_by=user).save()


@transaction.atomic
def set_text(*, transcript_id: int, text: str, user, checked: bool = False) -> ChatTranscript:
    """Correct the transcript. The machine's text and its timed segments stay as they were written."""
    text = (text or "").strip()
    if not text:
        raise TranscriptError("Type the corrected text first.")
    if len(text) > MAX_TEXT:
        raise TranscriptError("The corrected text is too long.")
    t = ChatTranscript.objects.select_for_update().get(id=transcript_id)
    old_status, old_text = t.status, t.text
    status = Status.CHECKED if checked else (Status.CANDIDATE if old_status == Status.REJECTED else old_status)
    if text == old_text and status == old_status:
        return t
    t.text, t.status = text, status
    if status != old_status:
        t.decided_by, t.decided_at = user, timezone.now()
    t.save(update_fields=["text", "status", "decided_by", "decided_at", "updated_at"])
    _log(t, old_status, old_text, user)
    return t


@transaction.atomic
def decide(*, transcript_id: int, status: str, user) -> ChatTranscript:
    """Mark a transcript checked or rejected, or put it back to not checked."""
    if status not in Status.values:
        raise TranscriptError("A transcript can be marked checked, rejected or not checked.")
    t = ChatTranscript.objects.select_for_update().get(id=transcript_id)
    if t.status == status:
        return t
    old = t.status
    t.status, t.decided_by, t.decided_at = status, user, timezone.now()
    t.save(update_fields=["status", "decided_by", "decided_at", "updated_at"])
    _log(t, old, t.text, user)
    return t


# ------------------------------------------------------------------ for other parts of the app


def message_numbers(source: ChatSource, media_ids, run_id=None) -> dict[int, int]:
    """file id -> the number (in the current reading) of the message that sent it, where one is linked."""
    links = list(ChatMediaLink.objects.filter(source=source, media_id__in=list(media_ids),
                                              status__in=media_links.LIVE).order_by("id"))
    at = media_links.resolve(links, run_id or source.current_run_id)
    out: dict[int, int] = {}
    for link in links:
        if link.id in at:
            out.setdefault(link.media_id, at[link.id])
    return out


def checked_by_message(proceeding, source: ChatSource, run_id=None) -> dict[int, list[dict]]:
    """Message number -> the checked transcripts of the files it sent. For a fixed copy made for others (an
    exhibit): only what someone checked, with what made it and who checked it."""
    rows = [t for t in (pick([x for x in r if x.status == Status.CHECKED])
                        for r in by_file(files(proceeding, source, include_video=True).values_list("id", flat=True)).values()) if t]
    at = message_numbers(source, [t.media_id for t in rows], run_id)
    names = dict(ChatMediaFile.objects.filter(id__in=[t.media_id for t in rows]).values_list("id", "name"))
    out: dict[int, list[dict]] = defaultdict(list)
    for t in rows:
        if t.media_id in at:
            out[at[t.media_id]].append({**transcript_out(t), "name": names[t.media_id]})
    return dict(out)


def _snippet(text: str, word: str) -> str:
    i = text.lower().find(word.lower())
    start = max(0, i - SNIPPET // 3) if i >= 0 else 0
    cut = text[start:start + SNIPPET].strip()
    return ("… " if start else "") + cut + (" …" if start + SNIPPET < len(text) else "")


def searchable(proceeding):
    """Match the same transcript the viewer shows. Choose the revision before filtering for search words."""
    newer = ChatTranscript.objects.filter(media_id=OuterRef("media_id"), id__gt=OuterRef("id"))
    return (ChatTranscript.objects.filter(media__in=visible.media(proceeding)).exclude(status=Status.REJECTED)
            .filter(~Exists(newer.exclude(status=Status.REJECTED))))


def search_provider(*, user, proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Global search over transcripts (search.providers). Only chats this proceeding can see (documents.scope
    through ``visible``); a hit is a transcript and says so, and opens the chat at the message that sent the file.
    Rejected transcripts are not searched."""
    words = [w for w in query.replace('"', " ").split() if w]
    chats = {s.id: s for s in visible.sources(proceeding)}
    if not words or not chats:
        return []
    qs = (searchable(proceeding).filter(media__source_id__in=chats)
          .select_related("media").order_by("-id"))
    for word in words:
        qs = qs.filter(text__icontains=word)
    found = list(qs[:limit])
    hits = []
    numbers: dict[int, dict[int, int]] = {}
    for t in found:
        source = chats[t.media.source_id]
        if source.id not in numbers:
            numbers[source.id] = message_numbers(source, [x.media_id for x in found if x.media.source_id == source.id])
        item, seq = source.version.evidence_item, numbers[source.id].get(t.media_id)
        url = f"/c/{proceeding.code}/chats/{item.label}?v={source.version.number}"
        if source.current_run_id:
            url += f"&gen={source.current_run.generation}"
        if seq:
            url += f"&msg={seq}"
        hits.append({
            "kind": "chat_transcript", "id": t.id, "label": item.label, "url": url,
            "title": f"Transcript of {t.media.name}",
            "snippet": f"Transcript · {t.model_name} · {t.get_status_display().lower()}: {_snippet(t.text, words[0])}",
            "score": sum(t.text.lower().count(w.lower()) for w in words),
        })
    return hits
