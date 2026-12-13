"""Making the exhibit copy of chat messages (plan C7c): what may be printed, gathering it, saving the copy.

``make`` takes the runs to print (``parts_of_excerpt`` or ``part_of_run``), refuses when anything in them is not for
court, draws the PDF (``chat_exhibit_pdf``) and stores it as a new evidence item of this case through
``documents.intake.import_file``. The stored file is write-once like every file: making the exhibit again makes
another item, never a new file under the old label. A ``ChatExhibit`` row records what the copy was made from.

Refused, with the list of reasons (``Refused.problems``), through ``review.policy``:

- a chat that is privileged, restricted or sealed in this case;
- a file of the excerpt that was added as its own evidence item and is privileged, restricted or sealed there;
- any message in the runs that carries a "not for court" mark (C7d).

Messages are printed from the reading the excerpt was made in, so a chat read again later changes nothing here.
"""

from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from datetime import UTC, timedelta

from django.db import transaction
from django.utils import timezone

from caseorg_core.chats.models import (ChatExcerpt, ChatMediaFile, ChatMediaLink, ChatMessage, ChatParseSettings,
                                       ChatSource, TranslationLayer)
from caseorg_core.chats.services import excerpts, marks, media_links, media_preview, translations
from caseorg_core.chats.services import transcripts as transcript_service
from caseorg_core.chats.services import visible as chat_scope
from caseorg_core.documents import intake, scope
from caseorg_core.documents.models import Acquisition, DocumentVersion
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from . import chat_exhibit_pdf as pdf
from . import chat_exhibit_spoken as spoken_tr
from .chat_exhibit_state import media_key, translation_files
from .models import ChatExhibit, ChatExhibitSource

MAX_MESSAGES = 2000
MAX_PHOTOS = 200
AI_METHODS = (TranslationLayer.Method.LOCAL_AI, TranslationLayer.Method.HOSTED_AI)
Status = translations.Status
CHECKED = {Status.CANDIDATE: "not checked", Status.APPROVED: "checked", Status.EDITED: "checked"}
PRIVILEGE_WORDS = {
    policy.PRIVILEGE_ASSERTED: "is marked privileged",
    policy.PRIVILEGE_DISPUTED: "has disputed privilege",
    policy.PRIVILEGE_POTENTIAL: "is flagged as possibly privileged and still needs your review",
    policy.RESTRICTED: "is under a restriction on its use",
    policy.SEALED: "is sealed",
}


class ExhibitError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Refused(ExhibitError):
    """Something in the runs is not for court. ``problems``: [{code, label, detail}]."""

    def __init__(self, problems: list[dict]):
        super().__init__("This exhibit can't be made: something in it is not for court.")
        self.problems = problems


@dataclass
class Part:
    source: ChatSource
    run: ExtractionRun
    from_seq: int
    to_seq: int
    offset_seconds: int


def parts_of_excerpt(proceeding, excerpt: ChatExcerpt) -> list[Part]:
    rows = list(excerpt.parts.select_related("source__version__evidence_item", "source__version__blob",
                                             "anchor__run").order_by("id"))
    if any(not excerpts._visible(proceeding, p) for p in rows):
        raise ExhibitError("A chat of this excerpt is no longer part of this case, so the exhibit can't be made.", 409)
    if any(p.anchor.run_id is None for p in rows) or not rows:
        raise ExhibitError("This excerpt has no messages to print.")
    for p in rows:
        offset = timedelta(seconds=p.offset_seconds)
        messages = ChatMessage.objects.filter(run_id=p.anchor.run_id, seq__range=(p.from_seq, p.to_seq),
                                              sent_at__isnull=False)
        if messages.exclude(sent_at__range=(excerpt.start_at - offset, excerpt.end_at - offset)).exists():
            raise ExhibitError("This saved range includes messages outside its time window. Select a smaller range.", 409)
    return [Part(p.source, p.anchor.run, p.from_seq, p.to_seq, p.offset_seconds) for p in rows]


def part_of_run(source: ChatSource, run: ExtractionRun | None, from_seq: int, to_seq: int) -> list[Part]:
    if run is None:
        raise ExhibitError("This chat has not been read yet.", 409)
    if from_seq > to_seq:
        raise ExhibitError("The run ends before it starts.")
    return [Part(source, run, from_seq, to_seq, source.clock_offset_seconds)]


def problems(proceeding, user, parts: list[Part], attachments) -> list[dict]:
    """Everything that keeps these runs out of a court paper; empty when they may be printed."""
    out = []
    for part, files in zip(parts, attachments, strict=True):
        version = part.source.version
        label = version.evidence_item.label
        flag = policy.privilege_block(proceeding, version=version)
        if flag is None:
            decision = policy.decide(user, proceeding, version=version, destination=policy.EXPORT_SHARED)
            # "Not approved for sharing" is about handing the chat itself over; making the copy is the user's step.
            flag = None if decision.allowed or decision.reason_code == policy.NOT_SHAREABLE else decision.reason_code
        if flag is not None:
            out.append({"code": flag, "label": label,
                        "detail": f"{label} (the chat) {PRIVILEGE_WORDS.get(flag, 'may not be used in court')}."})
        seqs = policy.marked_messages(part.source, run_id=part.run.id, seqs=range(part.from_seq, part.to_seq + 1))
        if seqs:
            out.append({"code": policy.MESSAGE_MARKED, "label": label, "seqs": seqs,
                        "detail": f"{label}: {marks.runs_text(seqs)} marked not for court."})
        permitted = set(chat_scope.media(proceeding).filter(pk__in=[m.pk for m, _ in files])
                        .values_list("pk", flat=True))
        for media, _ in files:
            if media.pk not in permitted:
                out.append({"code": policy.NO_GRANT, "label": label,
                            "detail": f"A file of {label} is unavailable in this case."})
                continue
            item = media.added_item
            flag = policy.shared_use_block(proceeding, item=item) if item is not None else None
            # Only an embedded ZIP member can be used without a separate grant here.
            if flag is not None and flag != policy.NO_GRANT:
                out.append({"code": flag, "label": item.label, "detail": f"{item.label} (the file {media.name}, added "
                            f"from {label}) {PRIVILEGE_WORDS[flag]}."})
    return out


def _media(part: Part) -> list[tuple[ChatMediaFile, int]]:
    """The files confirmed as sent by a message of the run, with that message's number in its reading."""
    links = list(ChatMediaLink.objects.filter(source=part.source, status=ChatMediaLink.Status.CONFIRMED)
                 .select_related("media__added_item").order_by("media__name", "id"))
    at = media_links.resolve(links, part.run.id)
    return [(k.media, at[k.id]) for k in links if k.id in at and part.from_seq <= at[k.id] <= part.to_seq]


def _utc(instant) -> str:
    return instant.astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _when(m: ChatMessage, offset: timedelta, teams=False) -> str:
    if m.sent_at is None:
        return f"time not read: “{m.sent_raw}”"
    out = f"{m.sent_local.replace('T', ' ') or m.sent_raw} as written"
    if teams:
        out = f"{m.sent_raw or 'No displayed time'} as written · record {_utc(m.sent_at)} UTC"
    if offset:
        return out + f" · {_utc(m.sent_at + offset)} UTC after the clock correction"
    return out if teams else out + f" · {_utc(m.sent_at)} UTC"


def _offset_words(seconds: int) -> str:
    return "none" if not seconds else f"{seconds:+d} seconds, applied to the UTC times"


def _translation(layer: TranslationLayer, label: str, t) -> dict:
    words = f"Translation · {translations.row_method_label(label, t)} · {t.get_status_display()}, {CHECKED[t.status]}"
    file = translations.source_file(t)
    if file:
        words += f" · {translations.IMPORT_PREFIX}{file['name']} ({file['evidence']})"
    elif t.provider and layer.method in AI_METHODS:
        words += " · machine translation, not certified"
    return {"label": words, "text": t.text}


def _transcripts(proceeding, part: Part, files: list[ChatMediaFile]) -> dict[int, dict]:
    """{media file id: {"label", "text"}}: the checked transcripts of the voice notes and videos in this part. Only a
    transcript someone checked is printed, labelled with the model that made it and who checked it; the recording
    stays the evidence."""
    wanted = {f.id for f in files}
    out = {}
    for seq, found in transcript_service.checked_by_message(proceeding, part.source, part.run.id).items():
        if not part.from_seq <= seq <= part.to_seq:
            continue
        for t in found:
            if t["media"] not in wanted:
                continue
            checked = f"checked by {t['decided_by'] or 'unknown'}"
            if t["decided_at"]:
                checked += f" on {t['decided_at']:%Y-%m-%d}"
            words = (f"Transcript · machine transcription ({t['model'] or 'local model'})"
                     + (", corrected by hand" if t["corrected"] else "")
                     + (f" · language {t['language']}" if t["language"] else "")
                     + f" · {checked} · not certified")
            out[t["media"]] = {"id": t["id"], "label": words, "text": t["text"]}
    return out


def _media_line(proceeding, part: Part, media: ChatMediaFile, visible: set[int], budget: list[int],
                transcript: dict | None, translation: dict | None = None) -> pdf.MediaLine:
    chat = part.source.version.evidence_item.label
    own = media.added_item if media.added_item_id in visible else None
    where = f"{own.label} (its own evidence item, from {chat})" if own else f"part of {chat} (chat)"
    line = pdf.MediaLine(name=media.name, kind=media.kind, kind_label=media.get_kind_display(), size=media.size,
                         sha256=media.sha256, where=where, transcript=transcript, transcript_translation=translation)
    if media.kind == ChatMediaFile.Kind.PHOTO:
        if budget[0] <= 0:
            line.note = f"not printed: more than {MAX_PHOTOS} photos"
            return line
        try:
            line.picture = str(media_preview.preview(media))
            budget[0] -= 1
        except media_preview.PreviewError as exc:
            line.note = f"not printed: {exc}"
    return line


def _section(proceeding, part: Part, attachments, layer: TranslationLayer | None, budget: list[int],
             with_transcripts: bool = False, left: spoken_tr.LeftOut | None = None) -> pdf.Section:
    """``left``: given when the layer's translations of the printed transcripts are to be printed too; what is left
    out of them is counted into it."""
    version = part.source.version
    settings = ChatParseSettings.objects.filter(run=part.run).first()
    teams = bool(settings and settings.profile_spec.get("utc_times"))
    rows = list(ChatMessage.objects.filter(run=part.run, seq__gte=part.from_seq, seq__lte=part.to_seq).order_by("seq"))
    if not rows or rows[0].seq != part.from_seq or rows[-1].seq != part.to_seq:
        raise ExhibitError("Those messages are not in this reading of the chat.", 404)
    found, layer_label, layer_words = {}, "", ""
    if layer is not None:
        layer_label = translations.method_label(layer, translations.origin(layer))
        found = translations.match(layer, part.run.id, [(m.seq, m.raw_sha256) for m in rows])
        found = {seq: t for seq, t in found.items() if t.status != Status.REJECTED}
        layer_words = f"translation into {layer.target_language}: {layer_label} ({len(found)} printed)"
    by_seq: dict[int, list[ChatMediaFile]] = {}
    for media, seq in attachments:
        by_seq.setdefault(seq, []).append(media)
    files = [f for group in by_seq.values() for f in group]
    visible = set(scope.visible_items(proceeding).filter(id__in=[f.added_item_id for f in files if f.added_item_id])
                  .values_list("id", flat=True))
    spoken = _transcripts(proceeding, part, files) if with_transcripts else {}
    spoken_words = {}
    if layer is not None and left is not None:
        spoken_words, not_printed = spoken_tr.translated(layer, layer_label, spoken)
        left.add(not_printed)
        if spoken_words:
            layer_words += f"; {len(spoken_words)} translated transcript{'' if len(spoken_words) == 1 else 's'} printed"
    offset = timedelta(seconds=part.offset_seconds)
    lines = []
    for m in rows:
        tags = ([m.get_kind_display()] if m.kind != ChatMessage.Kind.TEXT else []) + (["edited"] if m.edited else [])
        notes = [] if m.tz_status == ChatMessage.TzStatus.OK else [f"Time: {m.get_tz_status_display()}."]
        named = {f.name for f in by_seq.get(m.seq, [])}
        notes += [f"Names the file {r.get('name')}, which is not in the export or not confirmed as this message's."
                  for r in m.media_refs or [] if r.get("name") and r.get("name") not in named]
        lines.append(pdf.MessageLine(
            seq=m.seq, lines=(m.line_start, m.line_end), when=_when(m, offset, teams), sender=m.sender, marks=tags,
            text=m.body_text, notes=notes,
            translation=_translation(layer, layer_label, found[m.seq]) if m.seq in found else None,
            media=[_media_line(proceeding, part, f, visible, budget, spoken.get(f.id), spoken_words.get(f.id))
                   for f in by_seq.get(m.seq, [])]))
    span = marks.runs_text(range(part.from_seq, part.to_seq + 1))
    return pdf.Section(
        label=version.evidence_item.label, version=version.number, title=part.source.title,
        platform=part.source.get_platform_display(), file_name=version.original_name, sha256=version.blob.sha256,
        generation=part.run.generation, parser=settings.parser_version if settings else "not recorded",
        profile=settings.profile_key if settings else "not recorded",
        timezone=settings.reading_timezone if settings else part.source.timezone,
        offset=_offset_words(part.offset_seconds),
        span=span, layer=layer_words, messages=lines)


def _transcript_words(asked: bool, printed: int) -> str:
    if not asked:
        return "Voice notes and videos are listed; no transcript is printed."
    if not printed:
        return "Voice notes and videos are listed; none of them has a checked transcript, so none is printed."
    return ("A voice note's transcript is printed under it only when someone checked it, and is labelled with the "
            "model that made it and who checked it; it is not certified, and the recording is the evidence.")


def layers_for(proceeding, parts: list[Part], chosen: dict) -> dict[int, TranslationLayer]:
    """{source id: the layer to print}. ``chosen``: {evidence label: layer id}; a layer of another case or chat is
    refused rather than ignored."""
    out = {}
    for part in parts:
        layer_id = chosen.get(part.source.version.evidence_item.label)
        if not layer_id:
            continue
        layer = (chat_scope.layers(proceeding).filter(id=layer_id, source=part.source)
                 .select_related("imported_version__evidence_item", "imported_version__blob").first())
        if layer is None:
            raise ExhibitError("No such translation of that chat in this case.", 404)
        out[part.source.id] = layer
    return out


def make(*, proceeding, user, parts: list[Part], excerpt: ChatExcerpt | None = None, with_translations: bool = False,
         layers: dict | None = None, title: str = "", with_transcripts: bool = False,
         with_transcript_translations: bool = False) -> ChatExhibit:
    if sum(p.to_seq - p.from_seq + 1 for p in parts) > MAX_MESSAGES:
        raise ExhibitError(f"An exhibit copy holds at most {MAX_MESSAGES} messages. Make it in parts.")
    # Validate and print the very same links, even if a suggestion is reviewed while rendering.
    attachments = [_media(p) for p in parts]
    found = problems(proceeding, user, parts, attachments)
    if found:
        raise Refused(found)
    chosen = layers_for(proceeding, parts, layers or {}) if with_translations else {}
    inputs = translation_files(chosen.values())
    for ref in inputs:
        version = chat_scope.translation_file(proceeding, ref["evidence"], ref["sha256"]).first()
        if version is None:
            raise ExhibitError("The translation file is unavailable in this case.", 404)
        flag = policy.shared_use_block(proceeding, version=version)
        if flag:
            label = version.evidence_item.label
            reason = PRIVILEGE_WORDS.get(flag, "may not be used in court")
            raise Refused([{"code": flag, "label": label, "detail": f"{label} (the translation file) {reason}."}])
    budget = [MAX_PHOTOS]
    # Translations of transcripts only with both a layer and the transcripts chosen.
    asked = with_transcript_translations and with_transcripts and bool(chosen)
    left = spoken_tr.LeftOut() if asked else None
    sections = [_section(proceeding, p, files, chosen.get(p.source.id), budget, with_transcripts, left)
                for p, files in zip(parts, attachments, strict=True)]
    spoken = sum(1 for s in sections for m in s.messages for f in m.media if f.transcript)
    spoken_translated = sum(1 for s in sections for m in s.messages for f in m.media if f.transcript_translation)
    notes = _transcript_words(with_transcripts, spoken)
    if left is not None:
        notes += " " + spoken_tr.words(True, spoken_translated, left)
    labels = ", ".join(dict.fromkeys(s.label for s in sections))
    title = (title or "").strip()[:200] or (f"Exhibit copy of chat messages: {excerpt.title or labels}" if excerpt
                                            else f"Exhibit copy of {labels}, {sections[0].span}")
    now = timezone.now().replace(microsecond=0)
    about = ""
    if excerpt is not None:
        about = (f"Excerpt {excerpt.id}" + (f" “{excerpt.title}”" if excerpt.title else "")
                 + f", {_utc(excerpt.start_at)} to {_utc(excerpt.end_at)} UTC")
    doc = pdf.ExhibitDoc(title=title, case_label=proceeding.label or proceeding.code, made_at=now,
                         made_by=user.get_username(), excerpt=about, sections=sections,
                         translations=bool(chosen), transcripts=notes)
    data, pages = pdf.render(doc)
    made_from = f"Made in this app from {labels}" + (f" (excerpt {excerpt.id})" if excerpt else f", {sections[0].span}")
    result = intake.import_file(
        user=user, stream=io.BytesIO(data), filename=f"exhibit-copy-{labels.replace(', ', '-')}.pdf"[:120],
        proceeding=proceeding, request_id=f"chatx-{uuid.uuid4()}", kind=DocumentVersion.Kind.PDF,
        media_type="application/pdf", synthetic=all(p.source.version.evidence_item.is_synthetic for p in parts),
        meta=intake.ImportMeta(title=title[:300], method=Acquisition.Method.OTHER, received_from=made_from[:200],
                               received_on=now.date()))
    with transaction.atomic():
        exhibit = ChatExhibit.objects.create(
            proceeding=proceeding, excerpt=excerpt, evidence_item=result.version.evidence_item, version=result.version,
            title=title[:300], pdf_sha256=result.version.blob.sha256, pages=pages, created_by=user,
            sources=[{"label": s.label, "version": s.version, "sha256": s.sha256, "generation": s.generation,
                      "parser": s.parser, "timezone": s.timezone, "offset_seconds": p.offset_seconds,
                      "from_seq": p.from_seq, "to_seq": p.to_seq, "messages": len(s.messages),
                      "layer": chosen[p.source.id].id if p.source.id in chosen else None}
                     for s, p in zip(sections, parts)],
            facts={"excerpt": about, "translations": bool(chosen), "translation_files": inputs,
                   "media_links": [[media_key(f, seq) for f, seq in files] for files in attachments],
                   "transcripts": spoken,
                   "transcript_translations": spoken_translated,
                   "transcript_translations_left": left.counts if left is not None else None,
                   "photos_printed": MAX_PHOTOS - budget[0],
                   "files": sum(len(m.media) for s in sections for m in s.messages)})
        ChatExhibitSource.objects.bulk_create([
            ChatExhibitSource(exhibit=exhibit, source_version=p.source.version, generation=p.run.generation,
                              from_seq=p.from_seq, to_seq=p.to_seq) for p in parts])
    return exhibit


def out(proceeding, exhibit: ChatExhibit, here: bool | None = None) -> dict:
    """One copy as the lists show it. The item's label is given only while this case can still see it (``here``,
    looked up when the caller has not already)."""
    item = exhibit.evidence_item
    if here is None:
        here = scope.visible_items(proceeding).filter(id=item.id).exists()
    facts = exhibit.facts
    return {"id": exhibit.id, "title": exhibit.title, "label": item.label if here else None,
            "version": exhibit.version.number, "sha256": exhibit.pdf_sha256, "pages": exhibit.pages,
            "excerpt_id": exhibit.excerpt_id, "sources": exhibit.sources,
            "translations": facts.get("translations"), "transcripts": facts.get("transcripts") or 0,
            "transcript_translations": facts.get("transcript_translations") or 0,
            "files": facts.get("files") or 0, "photos_printed": facts.get("photos_printed") or 0,
            "created_at": exhibit.created_at,
            "created_by": exhibit.created_by.get_username() if exhibit.created_by_id else None}
