"""The languages the detector tells apart, as a setting (Settings › Chat languages).

Without a choice the installation's default set is used (Korean and English, and what ``CHAT_LANGUAGES`` adds). A
choice replaces that set; the languages a chat is translated into are always told apart as well. The choice is one
row on this machine (``ChatLanguageSetting``).

Changing the set changes no message and no stored language row by itself: the rows of a chat read earlier stay as
they were made until detection is run for it again ("Detect again"), which is the same queue task as after a chat is
read (services/languages.py) and replaces the rows made with another set.
"""

from __future__ import annotations

from collections import defaultdict

from caseorg_core import audit
from caseorg_core.audit import actions

from ..models import ChatLanguageSetting, ChatSource, MessageLanguage, TranslationLayer
from . import language_detect, languages

MIN_LANGUAGES = 2  # one language alone leaves the detector nothing to tell apart


class SettingError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _read_sources() -> list[tuple[int, int]]:
    """(chat id, its current reading) for every chat that has been read."""
    return list(ChatSource.objects.exclude(current_run=None).values_list("id", "current_run_id"))


def outdated() -> list[int]:
    """The chats whose language rows were made with another set of languages or another detector version."""
    engine = language_detect.engine
    if not engine.available():
        return []
    targets: dict[int, list[str]] = defaultdict(list)
    for source_id, target in TranslationLayer.objects.values_list("source_id", "target_language"):
        targets[source_id].append(target)
    version, out, wanted = engine.version(), [], {}
    for source_id, run_id in _read_sources():
        extra = tuple(sorted(set(targets.get(source_id, ()))))
        if extra not in wanted:
            wanted[extra] = ",".join(language_detect.configured(extra))
        rows = MessageLanguage.objects.filter(run_id=run_id)
        if rows.exclude(candidates=wanted[extra], detector=engine.name, detector_version=version).exists():
            out.append(source_id)
    return out


def state() -> dict:
    engine = language_detect.engine
    available = engine.available()
    row = ChatLanguageSetting.objects.filter(pk=1).select_related("updated_by").first()
    picked = list(row.codes()) if row else []
    return {
        "available": available, "detector": engine.name, "version": engine.version() if available else "",
        "supported": list(engine.supported()) if available else [],
        "chosen": picked, "is_set": bool(picked), "default": list(language_detect.default_languages()),
        "in_use": list(language_detect.configured()),
        "chats": len(_read_sources()), "outdated": len(outdated()),
        "updated_by": row.updated_by.get_username() if row and row.updated_by_id and picked else None,
        "updated_at": row.updated_at if row and picked else None,
    }


def save(codes, user) -> dict:
    """Choose the languages. Each must be one the detector can tell; at least two."""
    engine = language_detect.engine
    if not engine.available():
        raise SettingError("Language detection is not installed on this installation.", 409)
    asked = [str(c).strip().lower() for c in codes or []]
    bad = sorted({c for c in asked if not language_detect.CODE_RE.match(c)})
    if bad:
        raise SettingError(f"Not a language code: {', '.join(bad)}.")
    known = set(engine.supported())
    unknown = sorted(set(asked) - known)
    if unknown:
        raise SettingError(f"The detector can't tell {', '.join(unknown)}.")
    picked = sorted(set(asked))
    if len(picked) < MIN_LANGUAGES:
        raise SettingError("Choose at least two languages: with one alone there is nothing to tell apart.")
    row = ChatLanguageSetting.load()
    row.languages, row.updated_by = ",".join(picked), user
    row.save()
    audit.record(user, actions.SETTINGS_CHAT_LANGUAGES, target=("setting", "chat_languages", "Chat languages"),
                 detail={"languages": picked})
    return state()


def clear(user) -> dict:
    """Back to the installation's default set."""
    row = ChatLanguageSetting.objects.filter(pk=1).first()
    if row is not None and row.languages:
        row.languages, row.updated_by = "", user
        row.save()
        audit.record(user, actions.SETTINGS_CHAT_LANGUAGES, target=("setting", "chat_languages", "Chat languages"),
                     detail={"languages": "default"})
    return state()


def detect_again() -> int:
    """Queue the detection for every chat that has been read. Each task only works out what is missing or was made
    with another set of languages; no message is touched. Returns how many chats were queued."""
    if not language_detect.engine.available():
        raise SettingError("Language detection is not installed on this installation.", 409)
    sources = list(ChatSource.objects.exclude(current_run=None))
    for source in sources:
        languages.queue(source)
    return len(sources)
