"""Translation layers of a chat: creating one, finding a message's translation again, typing and reviewing.

A translation is matched to a message by the sha256 of the message's original bytes. When the same bytes occur
more than once the number in the export decides; when that does not settle it either (the chat was read again and
the numbers moved) the translation is not shown for any of them rather than guessed.

Nothing here edits a message. Every decision and edit is written to ``TranslationReview``.
"""

from __future__ import annotations

import re
from collections import defaultdict

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from caseorg_core.review import policy

from ..models import ChatMessage, ChatSource, ChatTranslation, TranslationJob, TranslationLayer, TranslationReview

LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3}$")
# Lines the app itself wrote ("You blocked this contact") and messages with no text are not translated.
SKIP_KINDS = (ChatMessage.Kind.SYSTEM, ChatMessage.Kind.DELETED, ChatMessage.Kind.CALL,
              ChatMessage.Kind.MEDIA_MISSING)
BATCH = 1000
PAGE_MAX = 500
Method, Status = TranslationLayer.Method, ChatTranslation.Status
ACTIVE_JOB = (TranslationJob.Status.QUEUED, TranslationJob.Status.RUNNING)
# A layer made from an earlier translation file (services/translation_import.py): what its rows and its log carry.
IMPORT_PREFIX = "imported from "
IMPORT_DESTINATION = "import"
IMPORT_LABEL = "Imported file"


class TranslationError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def translatable(run_id):
    return ChatMessage.objects.filter(run_id=run_id).exclude(body_text="").exclude(kind__in=SKIP_KINDS)


def match(layer: TranslationLayer, run_id, pairs: list[tuple[int, str]]) -> dict[int, ChatTranslation]:
    """The layer's translation for each (seq, raw_sha256) of one reading, keyed by that reading's seq."""
    out: dict[int, ChatTranslation] = {}
    for i in range(0, len(pairs), BATCH):
        part = pairs[i:i + BATCH]
        by_sha: dict[str, list[ChatTranslation]] = defaultdict(list)
        for t in ChatTranslation.objects.filter(layer=layer, raw_sha256__in={sha for _, sha in part}):
            by_sha[t.raw_sha256].append(t)
        moved: dict[int, ChatTranslation] = {}
        for seq, sha in part:
            rows = by_sha.get(sha) or []
            exact = next((t for t in rows if t.seq == seq), None)
            if exact is not None:
                out[seq] = exact
            elif len(rows) == 1:
                moved[seq] = rows[0]
        if moved:  # the number changed in a re-read: only when these bytes are one message in this reading
            once = dict(ChatMessage.objects.filter(run_id=run_id, raw_sha256__in={t.raw_sha256 for t in moved.values()})
                        .values_list("raw_sha256").annotate(n=Count("id")))
            out.update({seq: t for seq, t in moved.items() if once.get(t.raw_sha256) == 1})
    return out


def allowed(user, proceeding, source: ChatSource, destination: str) -> tuple[bool, str]:
    decision = policy.decide(user, proceeding, version=source.version, destination=destination)
    return decision.allowed, decision.reason_code.replace("_", " ")


def profile_for(method: str, profile_id=None):
    """The AI profile a layer of this method uses: the one named, or the default one for that destination."""
    from caseorg_core.ai.models import AiProfile

    where = "local" if method == Method.LOCAL_AI else "hosted"
    if profile_id in (None, ""):
        found = AiProfile.objects.filter(enabled=True, destination=method).order_by("-is_default", "name", "id").first()
        if found is None:
            raise TranslationError(f"Set up a {where} AI profile first (AI › Profiles).")
        return found
    found = AiProfile.objects.filter(id=profile_id).first()
    if found is None:
        raise TranslationError("That AI profile does not exist.")
    if not found.enabled:
        raise TranslationError(f"The AI profile {found.name!r} is turned off.")
    if found.destination != method:
        raise TranslationError(f"The AI profile {found.name!r} is not a {where} AI.")
    return found


def create_layer(*, user, proceeding, source: ChatSource, target_language: str, method: str,
                 profile_id=None) -> TranslationLayer:
    language = (target_language or "").strip()
    if not LANGUAGE_RE.match(language):
        raise TranslationError("Give the language as a code such as en, ko or fr-CA.")
    if method not in Method.values:
        raise TranslationError("Unknown way of translating.")
    profile = None
    if method != Method.MANUAL:
        profile = profile_for(method, profile_id)
        ok, why = allowed(user, proceeding, source, profile.destination)
        if not ok:
            raise TranslationError(f"This chat can't be sent to {profile.name} ({why}).", 403)
    return TranslationLayer.objects.create(proceeding=proceeding, source=source, target_language=language,
                                           method=method, ai_profile=profile, created_by=user)


def job_out(job: TranslationJob | None) -> dict | None:
    if job is None:
        return None
    problems, skipped = job.problems, job.skipped or {}
    if skipped.get("transcripts") or any(p.get("code", "").startswith("transcript") for p in problems):
        from . import visible

        layer = job.layer
        names = set(visible.media(layer.proceeding).filter(source=layer.source).values_list("name", flat=True))
        if "transcripts" in skipped:
            skipped = {**skipped, "transcripts": [n for n in skipped["transcripts"] if n in names]}
        problems = [
            {**p, "messages": [n for n in p["messages"] if n in names]}
            if p["code"].startswith("transcript") else p for p in problems
        ]
        problems = [p for p in problems if not p["code"].startswith("transcript") or p["messages"]]
    return {"job_id": job.job_id, "status": job.status, "status_label": job.get_status_display(), "done": job.done,
            "total": job.total, "cancel_requested": job.cancel_requested, "ai_profile": job.provider_name,
            "model": job.model_id, "destination": job.destination, "problems": problems, "error": job.error,
            "skipped": skipped or None, "same_language": job.same_language,
            "created_at": job.created_at, "finished_at": job.finished_at}


def source_file(t) -> dict | None:
    """The stored file an imported translation came from, else None. ``t``: a ChatTranslation or its values()."""
    get = t.get if isinstance(t, dict) else lambda k: getattr(t, k)
    if not get("provider").startswith(IMPORT_PREFIX):
        return None
    return {"name": get("provider")[len(IMPORT_PREFIX):], "evidence": get("model_id"), "sha256": get("input_sha256")}


def origin(layer: TranslationLayer) -> dict | None:
    """The file an imported layer came from and what of it was not matched; None for any other layer.

    Kept on the layer (``origin``, ``imported_version``) since chats 0013; a layer imported before that is read from
    its rows and its local import log, as it was then."""
    if layer.method != Method.MANUAL:
        return None
    if layer.origin:
        return {k: layer.origin.get(k) for k in ("name", "evidence", "sha256", "unmatched", "unmatched_count",
                                                  "imported_at")}
    row = (layer.translations.filter(provider__startswith=IMPORT_PREFIX).order_by("id")
           .values("provider", "model_id", "input_sha256").first())
    if row is None:
        return None
    job = next((j for j in layer.jobs.all() if j.destination == IMPORT_DESTINATION), None)
    left = next((p for p in (job.problems if job else []) if p.get("code") == "unmatched"), {})
    return {**source_file(row), "unmatched": left.get("items", []), "unmatched_count": left.get("count", 0),
            "imported_at": job.created_at if job else None}


def method_label(layer: TranslationLayer, imported) -> str:
    return IMPORT_LABEL if imported else layer.get_method_display()


def row_method_label(layer_label: str, t: ChatTranslation) -> str:
    """How one translation was made, in words: the layer's way when something wrote it (an AI, an imported file);
    a translation with no provider was typed by hand, whatever the layer."""
    return layer_label if t.provider else Method.MANUAL.label


def layer_out(layer: TranslationLayer, run_id=None) -> dict:
    from . import languages, transcript_translations

    counts = dict(layer.translations.values_list("status").annotate(n=Count("id")))
    profile = layer.ai_profile
    imported = origin(layer)
    return {
        "id": layer.id, "target_language": layer.target_language, "method": layer.method,
        "method_label": method_label(layer, imported), "status": layer.status, "imported_from": imported,
        "ai_profile": None if profile is None else {"id": profile.id, "name": profile.name, "model": profile.model_id,
                                                    "enabled": profile.enabled},
        "counts": {s: counts.get(s, 0) for s in Status.values},
        "total": translatable(run_id).count() if run_id else 0,
        "current_reading": run_id == layer.source.current_run_id,
        # Messages the detector found already written in this language: an AI run does not send them.
        "same_language": languages.same_language_count(run_id, layer.target_language),
        "transcripts": transcript_translations.counts(layer),
        "job": job_out(layer.jobs.first()), "created_at": layer.created_at,
    }


def _row(t: ChatTranslation, seq: int) -> dict:
    return {"id": t.id, "seq": seq, "text": t.text, "status": t.status, "status_label": t.get_status_display(),
            "provider": t.provider, "model": t.model_id, "source_file": source_file(t), "updated_at": t.updated_at}


def _pairs(run_id, from_seq: int, to_seq: int) -> list[tuple[int, str]]:
    return list(ChatMessage.objects.filter(run_id=run_id, seq__gte=from_seq, seq__lte=to_seq).order_by("seq")
                .values_list("seq", "raw_sha256"))


def page(layer: TranslationLayer, run_id, from_seq: int, to_seq: int) -> list[dict]:
    """The layer's translations for messages from_seq..to_seq of one reading (at most PAGE_MAX messages)."""
    to_seq = min(to_seq, from_seq + PAGE_MAX - 1)
    found = match(layer, run_id, _pairs(run_id, from_seq, to_seq))
    return [_row(t, seq) for seq, t in sorted(found.items())]


def _log(t: ChatTranslation, old_status: str, old_text: str, user) -> TranslationReview:
    return TranslationReview(translation=t, old_status=old_status, status=t.status, old_text=old_text,
                             new_text=t.text, decided_by=user)


@transaction.atomic
def set_text(*, layer: TranslationLayer, run_id, seq: int, text: str, user) -> dict:
    """Type or paste the translation of one message. Replacing what is there makes it ``edited``."""
    text = (text or "").strip()
    if not text:
        raise TranslationError("Type the translation first.")
    msg = ChatMessage.objects.filter(run_id=run_id, seq=seq).only("seq", "raw_sha256").first()
    if msg is None:
        raise TranslationError(f"Message {seq} is not in this chat.", 404)
    found = match(layer, run_id, [(msg.seq, msg.raw_sha256)]).get(seq)
    if found is None:
        t = ChatTranslation.objects.create(layer=layer, seq=msg.seq, raw_sha256=msg.raw_sha256, text=text,
                                           status=Status.APPROVED)
        _log(t, "", "", user).save()
        return _row(t, seq)
    t = ChatTranslation.objects.select_for_update().get(id=found.id)
    old_status, old_text = t.status, t.text
    t.text, t.status = text, Status.EDITED
    t.save(update_fields=["text", "status", "updated_at"])
    _log(t, old_status, old_text, user).save()
    return _row(t, seq)


@transaction.atomic
def decide(*, layer: TranslationLayer, run_id, status: str, from_seq: int | None = None, to_seq: int | None = None,
           user) -> int:
    """Approve or reject. No range: every candidate of the layer is approved. A range approves its candidates (one
    message alone may also be approved again after a rejection) or rejects everything in it."""
    if status not in (Status.APPROVED, Status.REJECTED):
        raise TranslationError("A translation can be approved or rejected.")
    if from_seq is None and to_seq is None:
        if status != Status.APPROVED:
            raise TranslationError("Choose the messages whose translation you reject.")
        ids = list(layer.translations.filter(status=Status.CANDIDATE).values_list("id", flat=True))
    else:
        lo = from_seq if from_seq is not None else to_seq
        hi = to_seq if to_seq is not None else from_seq
        if lo > hi:
            raise TranslationError("The range ends before it starts.")
        ids = [t.id for t in match(layer, run_id, _pairs(run_id, lo, hi)).values()]
        was = [Status.CANDIDATE, Status.REJECTED] if lo == hi else [Status.CANDIDATE]
    rows = ChatTranslation.objects.select_for_update().filter(id__in=ids)
    if status == Status.REJECTED:
        rows = rows.exclude(status=Status.REJECTED)
    elif from_seq is None and to_seq is None:
        rows = rows.filter(status=Status.CANDIDATE)
    else:
        rows = rows.filter(status__in=was)
    rows = list(rows)
    logs = []
    for t in rows:
        old = t.status
        t.status = status
        logs.append(_log(t, old, t.text, user))
    ChatTranslation.objects.filter(id__in=[t.id for t in rows]).update(status=status, updated_at=timezone.now())
    TranslationReview.objects.bulk_create(logs)
    return len(rows)
