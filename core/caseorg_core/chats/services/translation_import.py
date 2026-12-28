"""Bringing in an earlier translation of a Teams chat as its own layer (plan §8.4).

The file is a Purview ``_trans.html`` transcript: the same shape as the chat's own transcript (parsers/teams.py),
with translated wording. Each of its messages is paired with a message of the chat by the Teams message id and by
nothing else. A message whose id is missing, is not in the chat, or occurs more than once on either side is listed
as not matched; its translation is never put on a message by guessing.

The file itself is evidence. It is stored once through the ordinary import (documents.intake, write-once vault) as
an item of the proceeding, never as a chat. Where a translation came from is written on every row it produced:
``provider`` = "imported from <file name>", ``model_id`` = the stored item and version ("EV-0042 v1") and
``input_sha256`` = the sha256 of the file. Those rows travel with the layer; the list of what was not matched is
kept on a ``TranslationJob`` (destination "import"), the log of this one import on this machine.

Nothing here edits a message, the chat's original or the imported file.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from collections import Counter, defaultdict

from django.db import transaction
from django.utils import timezone

from caseorg_core.documents import scope
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.vault import UploadTooLarge

from ..models import (ChatMessage, ChatSource, ChatTranslation, Platform, TranslationJob, TranslationLayer,
                      TranslationReview)
from ..parsers import engine, profiles, teams
from . import translations
from .translations import IMPORT_DESTINATION, IMPORT_PREFIX, TranslationError

MAX_BYTES = 64 * 1024 * 1024
MAX_LISTED = 200
BATCH = 1000
STATUSES = (ChatTranslation.Status.APPROVED, ChatTranslation.Status.CANDIDATE)
REASONS = {
    "no_text": "It has no text",
    "no_id": "It has no Teams message id",
    "repeated_in_file": "Its Teams message id is in the file more than once",
    "not_in_chat": "No message of this chat has its Teams message id",
    "repeated_in_chat": "More than one message of this chat has its Teams message id",
}


def pair(run_id, parsed: list) -> tuple[list[tuple[tuple[int, str], str]], list[dict]]:
    """([((seq, raw_sha256) of the chat's message, translated text)], [what could not be matched and why])."""
    in_file = Counter(m.external_id for m in parsed if m.external_id)
    ids = list(in_file)
    in_chat: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for i in range(0, len(ids), BATCH):
        rows = ChatMessage.objects.filter(run_id=run_id, external_id__in=ids[i:i + BATCH])
        for ext, seq, sha in rows.values_list("external_id", "seq", "raw_sha256"):
            in_chat[ext].append((seq, sha))
    matched, unmatched = [], []
    for m in parsed:
        found = in_chat.get(m.external_id, [])
        if not m.body.strip():
            why = "no_text"
        elif not m.external_id:
            why = "no_id"
        elif in_file[m.external_id] > 1:
            why = "repeated_in_file"
        elif not found:
            why = "not_in_chat"
        elif len(found) > 1:
            why = "repeated_in_chat"
        else:
            matched.append((found[0], m.body.strip()))
            continue
        unmatched.append({"n": m.seq, "message_id": m.external_id, "sender": m.sender, "sent": m.sent_raw,
                          "reason": why, "reason_label": REASONS[why]})
    return matched, unmatched


def _read(upload) -> tuple[bytes, str]:
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise TranslationError("That file is too large to be a chat transcript.", 413)
    return raw, hashlib.sha256(raw).hexdigest()


def _check_new(proceeding, source, sha256: str) -> None:
    if ChatTranslation.objects.filter(layer__source=source, layer__proceeding=proceeding, input_sha256=sha256,
                                      provider__startswith=IMPORT_PREFIX).exists():
        raise TranslationError("This file is already a translation of this chat.", 409)


def import_transcript(*, user, proceeding, source: ChatSource, run_id, upload, filename: str,
                      target_language: str,
                      status: str = ChatTranslation.Status.APPROVED) -> dict:
    """Store the file and make a ``manual`` layer from it. Everything is checked before anything is stored."""
    if source.platform != Platform.TEAMS:
        raise TranslationError("A translated transcript can only be added to a Microsoft Teams chat.")
    if status not in STATUSES:
        raise TranslationError("An imported translation arrives approved or to review.")
    if run_id is None:
        raise TranslationError("This chat has not been read yet.")
    filename = (filename or "translation.html").replace("\\", "/").rsplit("/", 1)[-1].strip() or "translation.html"
    raw, sha256 = _read(upload)
    if not teams.looks_like_transcript(raw):
        raise TranslationError("That file is not a Teams transcript (a Purview _trans.html file is expected).")
    if sha256 == source.version.blob.sha256:
        raise TranslationError("That is this chat's own file, not a translation of it.")
    _check_new(proceeding, source, sha256)
    parsed = engine.parse(raw, profiles.get("teams-purview")).messages
    matched, unmatched = pair(run_id, parsed)
    if not matched:
        raise TranslationError("No message in that file has the Teams message id of a message in this chat. "
                               "Nothing was stored.")
    request_id = "tr-" + hashlib.sha256(f"{proceeding.code}\0{source.id}\0{sha256}".encode()).hexdigest()[:48]
    with transaction.atomic():
        # Matching can take time. Serialize the write for this chat and check again
        # after any competing import has completed. An intake replay alone would
        # still allow two layers pointing at the same file.
        if not ChatSource.objects.select_for_update().filter(pk=source.pk, version_id=source.version_id).exists():
            raise TranslationError("This chat is no longer available.", 404)
        scope.require_version(proceeding, source.version)
        _check_new(proceeding, source, sha256)
        # Validate the language before the write-once vault receives any bytes.
        layer = translations.create_layer(user=user, proceeding=proceeding, source=source,
                                          target_language=target_language, method=TranslationLayer.Method.MANUAL)
        # Reuse an unambiguous Purview acquisition visible in this case.
        items = scope.visible_acquisitions(proceeding).filter(
            request_id__startswith="pv-", blob__sha256=sha256).values("evidence_item_id")
        existing = list(DocumentVersion.objects.filter(
            evidence_item_id__in=items, blob__sha256=sha256, kind=DocumentVersion.Kind.HTML,
        ).select_related("evidence_item", "blob")[:2])
        if len(existing) == 1:
            version, already_stored = existing[0], True
        else:
            try:
                stored = import_file(user=user, stream=io.BytesIO(raw), filename=filename, proceeding=proceeding,
                                     request_id=request_id, meta=ImportMeta(),
                                     fallback_kind=DocumentVersion.Kind.OTHER, max_bytes=MAX_BYTES)
            except UploadTooLarge as exc:
                raise TranslationError("That file is too large to be a chat transcript.", 413) from exc
            version, already_stored = stored.version, stored.replayed
        if not scope.all_visible_versions(proceeding).filter(pk=version.pk).exists():
            raise TranslationError("The translation file is unavailable in this case.", 404)
        if version.blob.sha256 != sha256:
            raise TranslationError("The file changed while it was being stored. Nothing was imported.", 409)
        now = timezone.now()
        layer.imported_version = version
        layer.origin = {"name": filename, "evidence": f"{version.evidence_item.label} v{version.number}",
                        "sha256": sha256, "unmatched": unmatched[:MAX_LISTED], "unmatched_count": len(unmatched),
                        "imported_at": now.isoformat()}
        layer.save(update_fields=["imported_version", "origin", "updated_at"])
        job = TranslationJob.objects.create(
            job_id=str(uuid.uuid4()), layer=layer, status=TranslationJob.Status.DONE, total=len(parsed),
            done=len(matched), provider_name=filename[:120], destination=IMPORT_DESTINATION, requested_by=user,
            model_id=f"{version.evidence_item.label} v{version.number}", finished_at=now, heartbeat_at=now,
            problems=[{"code": "unmatched", "count": len(unmatched), "items": unmatched[:MAX_LISTED]}])
        rows = ChatTranslation.objects.bulk_create([
            ChatTranslation(layer=layer, seq=seq, raw_sha256=sha, text=text, status=status,
                            provider=(IMPORT_PREFIX + filename)[:120], model_id=job.model_id, input_sha256=sha256,
                            job_id=job.job_id)
            for (seq, sha), text in matched], batch_size=BATCH)
        TranslationReview.objects.bulk_create([
            TranslationReview(translation=t, old_status="", status=t.status, old_text="", new_text=t.text,
                              decided_by=user) for t in rows], batch_size=BATCH)
    return {"layer": translations.layer_out(layer, run_id), "matched": len(matched), "in_file": len(parsed),
            "unmatched": unmatched[:MAX_LISTED], "unmatched_count": len(unmatched),
            "file": {"name": filename, "label": version.evidence_item.label, "version": version.number,
                     "sha256": sha256, "already_stored": already_stored}}
