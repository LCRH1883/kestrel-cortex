"""Translations of a chat's checked voice-note transcripts, in the chat's translation layers.

Only a transcript somebody checked is translated: a translation of unchecked machine text would stack one guess on
another. The translation belongs to the layer and to that transcript; it is typed by hand or proposed by the
layer's AI as a ``candidate``, and every decision and edit is written to ``TranscriptTranslationReview``. It also
records the sha256 of the transcript text it was made from, so a transcript corrected afterwards shows its
translation as out of date instead of passing it off as current.

Sending to an AI follows the same rules as the chat's messages: the chat's own policy decision is asked by the
batch run before every request, a transcript whose message is marked not for court is never sent to a hosted AI,
and neither is one whose file was added as evidence and may not go there itself. Nothing here changes a transcript,
a message or the sound.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from caseorg_core.review import policy

from ..models import (ChatMediaFile, ChatTranscript, ChatTranslation, TranscriptTranslation,
                      TranscriptTranslationReview, TranslationLayer)
from . import transcripts, translations, visible
from .translations import TranslationError

Status = ChatTranslation.Status
SENDER = "voice note transcript"
CHUNK = 10
CHUNK_CHARS = 12_000
MAX_TEXT = 20_000


def text_sha(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def eligible(proceeding, source, media_ids=None) -> list[ChatTranscript]:
    """The checked transcript of each file of the chat (the newest checked one), by file. ``media_ids``: only of
    those files of the chat."""
    ids = transcripts.files(proceeding, source, include_video=True).values_list("id", flat=True)
    if media_ids is not None:
        ids = ids.filter(id__in=list(media_ids))
    rows = (transcripts.pick([t for t in r if t.status == ChatTranscript.Status.CHECKED])
            for r in transcripts.by_file(ids).values())
    return sorted((t for t in rows if t is not None and t.text.strip()), key=lambda t: t.media_id)


def rows_for(layer: TranslationLayer, transcript_ids) -> dict[int, TranscriptTranslation]:
    """Transcript id -> the layer's translation of it."""
    found = TranscriptTranslation.objects.filter(layer=layer, transcript_id__in=list(transcript_ids))
    return {t.transcript_id: t for t in found.select_related("transcript")}


def outdated(row: TranscriptTranslation) -> bool:
    """The transcript was corrected after this was written: it translates an earlier text."""
    return row.source_sha256 != text_sha(row.transcript.text)


def counts(layer: TranslationLayer) -> dict:
    """For the layer's summary: checked transcripts of the chat, how many have a translation here, how many of
    those are still to review, and how many of the ones to review were made from an earlier text of the transcript
    (``approve_all`` leaves those)."""
    checked = eligible(layer.proceeding, layer.source)
    rows = rows_for(layer, [t.id for t in checked])
    review = [r for r in rows.values() if r.status == Status.CANDIDATE]
    return {"checked": len(checked), "translated": len(rows), "to_review": len(review),
            "outdated": sum(1 for r in review if outdated(r))}


def _method(layer: TranslationLayer) -> str:
    return translations.method_label(layer, translations.origin(layer))


def row_out(row: TranscriptTranslation, layer: TranslationLayer, method_label: str | None = None) -> dict:
    label = method_label if method_label is not None else _method(layer)
    return {
        "id": row.id, "transcript": row.transcript_id, "media": row.transcript.media_id, "text": row.text,
        "status": row.status, "status_label": row.get_status_display(), "provider": row.provider,
        "model": row.model_id, "method_label": translations.row_method_label(label, row),
        "stale": outdated(row), "updated_at": row.updated_at,
    }


def listing(layer: TranslationLayer) -> dict:
    checked = eligible(layer.proceeding, layer.source)
    rows, label = rows_for(layer, [t.id for t in checked]), _method(layer)
    return {"layer": layer.id, "target_language": layer.target_language, "method": layer.method,
            "method_label": label, "checked": [t.id for t in checked],
            "translations": [row_out(rows[t.id], layer, label) for t in checked if t.id in rows]}


def _transcript(layer: TranslationLayer, transcript_id: int) -> ChatTranscript:
    files = visible.media(layer.proceeding).filter(source=layer.source)
    t = ChatTranscript.objects.filter(id=transcript_id, media__in=files).first()
    if t is None:
        raise TranslationError("That transcript is not in this chat.", 404)
    return t


def _log(row: TranscriptTranslation, old_status: str, old_text: str, user) -> None:
    TranscriptTranslationReview(translation=row, old_status=old_status, status=row.status, old_text=old_text,
                                new_text=row.text, decided_by=user).save()


@transaction.atomic
def set_text(*, layer: TranslationLayer, transcript_id: int, text: str, user) -> dict:
    """Type or paste the translation of a checked transcript. Replacing what is there makes it ``edited``."""
    text = (text or "").strip()
    if not text:
        raise TranslationError("Type the translation first.")
    t = _transcript(layer, transcript_id)
    if t.status != ChatTranscript.Status.CHECKED:
        raise TranslationError("Mark the transcript checked first; only a checked transcript is translated.", 409)
    row = TranscriptTranslation.objects.select_for_update().filter(layer=layer, transcript=t).first()
    if row is None:
        row = TranscriptTranslation.objects.create(layer=layer, transcript=t, source_sha256=text_sha(t.text),
                                                   text=text, status=Status.APPROVED)
        _log(row, "", "", user)
    else:
        old_status, old_text = row.status, row.text
        row.text, row.status, row.source_sha256 = text, Status.EDITED, text_sha(t.text)
        row.save(update_fields=["text", "status", "source_sha256", "updated_at"])
        _log(row, old_status, old_text, user)
    return row_out(row, layer)


@transaction.atomic
def decide(*, layer: TranslationLayer, transcript_id: int, status: str, user) -> dict:
    if status not in (Status.APPROVED, Status.REJECTED):
        raise TranslationError("A translation can be approved or rejected.")
    t = _transcript(layer, transcript_id)
    row = TranscriptTranslation.objects.select_for_update().filter(layer=layer, transcript=t).first()
    if row is None:
        raise TranslationError("This transcript has no translation in this layer.", 404)
    if row.status != status:
        old = row.status
        row.status = status
        row.save(update_fields=["status", "updated_at"])
        _log(row, old, row.text, user)
    return row_out(row, layer)


@transaction.atomic
def approve_all(*, layer: TranslationLayer, user) -> int:
    """The transcript half of "Approve all": every translation of the layer still to review whose transcript is the
    checked one shown and has not been corrected since. One made from an earlier text is left to be looked at on
    its own. Each approval is written to the log, as when it is approved alone. Returns how many were approved."""
    ids = [t.id for t in eligible(layer.proceeding, layer.source)]
    rows = (TranscriptTranslation.objects.select_for_update(of=("self",))
            .filter(layer=layer, transcript_id__in=ids, status=Status.CANDIDATE).select_related("transcript"))
    done = 0
    for row in rows:
        if outdated(row):
            continue
        row.status = Status.APPROVED
        row.save(update_fields=["status", "updated_at"])
        _log(row, Status.CANDIDATE, row.text, user)
        done += 1
    return done


# ------------------------------------------------------------------ the batch run (services/translate_job.py)


@dataclass
class Pending:
    todo: list[tuple[ChatTranscript, str]] = field(default_factory=list)  # (transcript, its file's name)
    total: int = 0  # transcripts that may be sent: those to do and those already translated
    held: list[str] = field(default_factory=list)  # file names not sent to this destination


def _may_send(user, proceeding, media: ChatMediaFile, destination: str) -> bool:
    """A file added as evidence carries its own tag: its transcript goes where the item itself may go."""
    if destination not in policy.MARKS_APPLY or media.added_item_id is None:
        return True
    return policy.decide(user, proceeding, item=media.added_item, destination=destination).allowed


def pending(layer: TranslationLayer, destination: str, user) -> Pending:
    """The checked transcripts of the chat that can be sent to ``destination`` and what is still to translate: one
    with no translation here, or with an unreviewed AI proposal made from an earlier text of the transcript."""
    source, out = layer.source, Pending()
    checked = eligible(layer.proceeding, source)
    if not checked:
        return out
    held = policy.skipped_for(source, destination, source.current_run_id)
    at = transcripts.message_numbers(source, [t.media_id for t in checked]) if held else {}
    media = {m.id: m for m in ChatMediaFile.objects.filter(id__in=[t.media_id for t in checked])
             .select_related("added_item")}
    rows = rows_for(layer, [t.id for t in checked])
    for t in checked:
        file = media[t.media_id]
        if at.get(t.media_id) in held or not _may_send(user, layer.proceeding, file, destination):
            out.held.append(file.name)
            continue
        out.total += 1
        row = rows.get(t.id)
        outdated = (row is not None and row.status == Status.CANDIDATE and row.provider
                    and row.source_sha256 != text_sha(t.text))
        if row is None or outdated:
            out.todo.append((t, file.name))
    return out


def chunks(todo: list[tuple[ChatTranscript, str]]):
    """Lists of transcripts small enough for one request."""
    part, size = [], 0
    for item in todo:
        n = len(item[0].text)
        if part and (len(part) >= CHUNK or size + n > CHUNK_CHARS):
            yield part
            part, size = [], 0
        part.append(item)
        size += n
    if part:
        yield part


def send(job, profile, part: list[tuple[ChatTranscript, str]]) -> tuple[int, list[dict]]:
    """Ask the AI for the translation of these transcripts; (how many were saved, problems). The same checks as for
    messages: an answer left out, doubled or empty saves nothing for that transcript."""
    from caseorg_core.ai.services import providers

    from . import translate_job, translate_left_out

    layer = job.layer
    # A batch may have waited behind many message translations. Re-check its exact inputs before sending.
    files = visible.media(layer.proceeding).filter(source=layer.source)
    current = ChatTranscript.objects.filter(id__in=[t.id for t, _ in part], media__in=files,
                                             status=ChatTranscript.Status.CHECKED).select_related("media__added_item")
    allowed = {t.id: t.text for t in current
               if _may_send(job.requested_by, layer.proceeding, t.media, profile.destination)}
    if any(allowed.get(t.id) != t.text for t, _ in part):
        raise TranslationError("A transcript or its permission changed during the run.")
    names = {t.id: name for t, name in part}
    fits = [(t, name) for t, name in part if len(t.text) <= MAX_TEXT]
    problems = [{"code": "transcript_long", "messages": [n for t, n in part if len(t.text) > MAX_TEXT]}]
    if not fits:
        return 0, [p for p in problems if p["messages"]]
    request = translate_left_out.Request([(t.id, SENDER, t.text) for t, _ in fits], max(t.id for t, _ in fits))
    system, prompt = translate_job.build(layer.target_language, [], request.send, [])
    system, prompt = providers.completion_text(profile, layer.proceeding, system, prompt)
    sent = hashlib.sha256(f"{system}\n\n{prompt}".encode()).hexdigest()
    valid, found = {}, []
    if request.send:
        answer = providers.adapter_for(profile).complete(
            profile, system, prompt, max_tokens=translate_job.MAX_TOKENS,
            timeout=min(max(profile.timeout_s or 60, 120), translate_job.ASK_TIMEOUT_S))
        valid, found = translate_job.check_reply(answer, [m[0] for m in request.send])
    valid, found, marked = request.answers(valid, found)
    unsaved = sorted({names[n] for p in found if p["code"] != "extra" for n in p["messages"] if n in names})
    problems.append({"code": "transcript", "messages": unsaved})
    problems.append({"code": "transcript_left_out", "messages": [names[n] for n in marked]})
    saved = 0
    for t, _ in fits:
        if t.id in valid and _save(layer, t, valid[t.id], sent, profile, job):
            saved += 1
    return saved, [p for p in problems if p["messages"]]


@transaction.atomic
def _save(layer, t: ChatTranscript, text: str, sent: str, profile, job) -> bool:
    """Keep the AI's proposal. What somebody typed or decided meanwhile stays."""
    fresh = ChatTranscript.objects.filter(id=t.id, status=ChatTranscript.Status.CHECKED, text=t.text).exists()
    if not fresh:  # corrected or un-checked while the AI was answering: its answer is for another text
        return False
    made = {"source_sha256": text_sha(t.text), "text": text, "input_sha256": sent, "provider": profile.name,
            "model_id": profile.model_id, "job_id": job.job_id}
    row = TranscriptTranslation.objects.select_for_update().filter(layer=layer, transcript=t).first()
    if row is None:
        TranscriptTranslation.objects.create(layer=layer, transcript=t, **made)
        return True
    if row.status != Status.CANDIDATE or not row.provider or row.source_sha256 == made["source_sha256"]:
        return False
    old_text = row.text
    for k, v in made.items():
        setattr(row, k, v)
    row.updated_at = timezone.now()
    row.save(update_fields=[*made, "updated_at"])
    _log(row, Status.CANDIDATE, old_text, job.requested_by)
    return True
