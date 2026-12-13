"""The language of each message of a chat: working it out (queue task), and what the rest of the app asks of it.

After a chat is read (and when asked, for a chat read earlier) a queue task looks at every message that has text
and writes one ``MessageLanguage`` row beside it. No message is touched. The task only does what is missing, so a
stopped or repeated task replays; a long chat is worked through in several tasks, each within the queue's time
limit. Rows made with another set of languages or another version of the detector are worked out again.

Without the detector on this installation nothing is written and everything that uses the rows behaves as it did
before: no language marks, nothing left out of a translation run.
"""

from __future__ import annotations

import logging
import time

from django.db import transaction
from django.db.models import Count, Q
from django_q.tasks import async_task

from ..language_models import MIXED
from ..models import ChatSource, MessageLanguage, TranslationLayer
from . import language_detect, translations

log = logging.getLogger(__name__)

TASK = "caseorg_core.chats.services.languages.run"
BUDGET_S = 300  # no new batch after this long in one task; the rest goes to a follow-up task
BATCH = 500
UNKNOWN = "unknown"  # how "no language could be told" is asked for in a filter
clock = time.monotonic


def for_source(source: ChatSource) -> tuple[str, ...]:
    """The languages detection chooses among for this chat."""
    targets = TranslationLayer.objects.filter(source=source).values_list("target_language", flat=True)
    return language_detect.configured(tuple(targets))


def queue(source: ChatSource) -> None:
    """Queue the detection once the surrounding transaction commits."""
    source_id = source.id
    transaction.on_commit(lambda: _enqueue(source_id))


def _enqueue(source_id: int) -> None:
    async_task(TASK, source_id, task_name=f"chat-language-{source_id}-{int(time.time())}")


def run(source_id: int, budget_s: float = BUDGET_S) -> str:
    source = ChatSource.objects.filter(id=source_id).first()
    if source is None or source.current_run_id is None:
        return "nothing"
    engine = language_detect.engine
    if not engine.available():
        return "unavailable"
    try:
        more = _detect(source, clock() + budget_s)
    except Exception:  # noqa: BLE001 - derived rows only; the chat itself is unaffected
        log.exception("Language detection for chat %s failed", source_id)
        return "failed"
    if more:
        _enqueue(source_id)
        return "continuing"
    return "done"


def _detect(source: ChatSource, deadline: float) -> bool:
    """True when the time ran out and messages are left for a follow-up task."""
    engine, run_id = language_detect.engine, source.current_run_id
    languages = for_source(source)
    candidates, version = ",".join(languages), engine.version()
    rows = MessageLanguage.objects.filter(run_id=run_id)
    rows.exclude(candidates=candidates, detector=engine.name, detector_version=version).delete()
    last = 0
    while True:
        if clock() > deadline:
            return True
        batch = list(translations.translatable(run_id).filter(seq__gt=last).order_by("seq")
                     .values_list("seq", "raw_sha256", "body_text")[:BATCH])
        if not batch:
            return False
        last = batch[-1][0]
        have = set(rows.filter(seq__in=[m[0] for m in batch]).values_list("seq", flat=True))
        new = []
        for seq, sha, text in batch:
            if seq in have:
                continue
            found = language_detect.detect(text, languages)
            new.append(MessageLanguage(run_id=run_id, seq=seq, raw_sha256=sha, language=found.language,
                                       parts=",".join(found.parts), confidence=found.confidence,
                                       detector=engine.name, detector_version=version, candidates=candidates))
        MessageLanguage.objects.bulk_create(new, ignore_conflicts=True)


# ------------------------------------------------------------------ what the rest of the app asks


def by_seq(run_id, seqs) -> dict[int, list[str]]:
    """Message number -> its language(s): one code, several for a mixed message. Unknown ones are left out."""
    out: dict[int, list[str]] = {}
    rows = MessageLanguage.objects.filter(run_id=run_id, seq__in=list(seqs)).exclude(language="")
    for seq, language, parts in rows.values_list("seq", "language", "parts"):
        out[seq] = parts.split(",") if language == MIXED else [language]
    return out


def filter_code(raw: str | None) -> str | None:
    """A language filter as asked for: a code, ``mul`` or ``unknown``; None when it is not one."""
    code = (raw or "").strip().lower()
    return code if code == UNKNOWN or language_detect.CODE_RE.match(code) or code == MIXED else None


def seqs_in(run_id, code: str):
    """The numbers of the messages in a language (a mixed message counts for each of its languages)."""
    rows = MessageLanguage.objects.filter(run_id=run_id)
    if code == UNKNOWN:
        rows = rows.filter(language="")
    elif code == MIXED:
        rows = rows.filter(language=MIXED)
    else:  # every code has two letters, so a code is found in "ko,en" only as itself
        rows = rows.filter(Q(language=code) | Q(language=MIXED, parts__contains=code))
    return rows.values("seq")


def same_language(run_id, target_language: str) -> set[int]:
    """The messages already written (wholly) in the language a layer translates into."""
    code = language_detect.base(target_language)
    if not code or run_id is None:
        return set()
    return set(MessageLanguage.objects.filter(run_id=run_id, language=code).values_list("seq", flat=True))


def same_language_count(run_id, target_language: str) -> int:
    code = language_detect.base(target_language)
    if not code or run_id is None:
        return 0
    return MessageLanguage.objects.filter(run_id=run_id, language=code).count()


def summary(source: ChatSource, run_id=None) -> dict:
    """For the Translation tab and the language filter: how many messages are in each language."""
    engine = language_detect.engine
    available = engine.available()
    run_id = run_id or source.current_run_id
    languages = for_source(source)
    total = translations.translatable(run_id).count() if run_id else 0
    rows = MessageLanguage.objects.filter(run_id=run_id) if run_id else MessageLanguage.objects.none()
    counts = dict(rows.values_list("language").annotate(n=Count("id")))
    detected = sum(counts.values())
    stale = available and rows.exclude(candidates=",".join(languages), detector=engine.name,
                                       detector_version=engine.version()).exists()
    named = sorted(((c, n) for c, n in counts.items() if c and c != MIXED), key=lambda x: (-x[1], x[0]))
    return {
        "available": available, "detector": engine.name, "version": engine.version() if available else "",
        "languages": list(languages), "total": total, "detected": detected, "pending": max(0, total - detected),
        "counts": [{"language": c, "count": n} for c, n in named], "mixed": counts.get(MIXED, 0),
        "unknown": counts.get("", 0), "stale": bool(stale),
    }
