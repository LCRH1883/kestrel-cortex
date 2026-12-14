"""Which language a chat message is written in, worked out on this machine.

The detector is lingua (``lingua-language-detector``), imported only when a message is actually looked at, so the
app starts, and the tests run, without the package: detection is then "not available" and nothing else changes. It
chooses among a small set of languages (the ones chosen in Settings, or without a choice Korean and English and
what ``CHAT_LANGUAGES`` adds; and always the languages the chat's translations are made into): a small set is both
faster and more often right on short messages. A language outside the set is therefore never named; text in it is
read as the nearest language of the set, or as unknown.

What is too little to tell is **unknown, never guessed**: links, e-mail addresses, @names, numbers and emoji are
not text; a word or two, or a few capitalised words (a name), is not enough. The text is looked at one writing
system at a time (Hangul, Latin, ...), because that is where a message in two languages divides most surely; when
two parts each have enough text and are in different languages the message is mixed (``mul``).

``engine`` is what everything else uses; a test puts a fake there.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from django.conf import settings

from ..language_models import MIXED, ChatLanguageSetting

DEFAULT_LANGUAGES = ("ko", "en")
MIN_CONFIDENCE = 0.75
MAX_CHARS = 2000  # of a long message, the start is enough to tell
NOT_TEXT_RE = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\S+|@\w+", re.IGNORECASE)
CODE_RE = re.compile(r"^[a-z]{2}$")
# Writing systems where one character is a syllable or a word: a few characters are already a sentence.
DENSE = {"HANGUL", "CJK", "KANA"}


@dataclass(frozen=True)
class Found:
    language: str = ""  # "" = unknown, "mul" = mixed
    parts: tuple[str, ...] = ()
    confidence: float | None = None


UNKNOWN = Found()


class Engine(Protocol):
    name: str

    def available(self) -> bool:
        """Whether the detector can run on this installation."""

    def version(self) -> str: ...

    def known(self, codes) -> tuple[str, ...]:
        """Of these language codes, the ones the detector can tell, sorted."""

    def supported(self) -> tuple[str, ...]:
        """Every language code the detector can tell, sorted (what Settings offers)."""

    def confidences(self, text: str, languages: tuple[str, ...]) -> list[tuple[str, float]]:
        """(language code, 0..1) for ``text`` among ``languages``, most likely first."""


class LinguaEngine:
    name = "lingua"
    package = "lingua-language-detector"

    def available(self) -> bool:
        return importlib.util.find_spec("lingua") is not None

    def version(self) -> str:
        try:
            return importlib.metadata.version(self.package)
        except importlib.metadata.PackageNotFoundError:
            return ""

    @staticmethod
    def _language(code: str):
        from lingua import IsoCode639_1, Language

        try:
            return Language.from_iso_code_639_1(IsoCode639_1.from_str(code))
        except (ValueError, TypeError):
            return None

    def known(self, codes) -> tuple[str, ...]:
        return tuple(sorted({c for c in codes if CODE_RE.match(c) and self._language(c) is not None}))

    def supported(self) -> tuple[str, ...]:
        from lingua import Language

        return tuple(sorted(lang.iso_code_639_1.name.lower() for lang in Language.all()))

    @staticmethod
    @lru_cache(maxsize=8)
    def _detector(languages: tuple[str, ...]):
        from lingua import LanguageDetectorBuilder

        return LanguageDetectorBuilder.from_languages(*[LinguaEngine._language(c) for c in languages]).build()

    def confidences(self, text: str, languages: tuple[str, ...]) -> list[tuple[str, float]]:
        values = self._detector(languages).compute_language_confidence_values(text)
        return [(v.language.iso_code_639_1.name.lower(), float(v.value)) for v in values]


engine: Engine = LinguaEngine()


def base(code: str) -> str:
    """The language of a BCP-47 tag: en-CA -> en."""
    return (code or "").split("-", 1)[0].strip().lower()


def default_languages() -> tuple[str, ...]:
    """The installation's default set: Korean and English, and what ``CHAT_LANGUAGES`` (setting or environment,
    comma separated) adds."""
    raw = getattr(settings, "CHAT_LANGUAGES", None) or os.environ.get("CHAT_LANGUAGES", "")
    added = raw.replace(";", ",").split(",") if isinstance(raw, str) else list(raw)
    codes = {base(c) for c in (*DEFAULT_LANGUAGES, *added)}
    return tuple(sorted(c for c in codes if CODE_RE.match(c)))


def chosen() -> tuple[str, ...]:
    """The languages chosen in Settings (``ChatLanguageSetting``); empty when nothing is set there."""
    row = ChatLanguageSetting.objects.filter(pk=1).first()
    return row.codes() if row else ()


def configured(extra=()) -> tuple[str, ...]:
    """The languages detection chooses among: the ones chosen in Settings, or without a choice the default set;
    and ``extra`` (the languages a chat is translated into). With the detector present, only languages it can
    tell."""
    codes = {base(c) for c in (*(chosen() or default_languages()), *extra)}
    codes = {c for c in codes if CODE_RE.match(c)}
    return engine.known(codes) if engine.available() else tuple(sorted(codes))


@lru_cache(maxsize=4096)
def _script(ch: str) -> str:
    if not ch.isalpha():
        return ""
    name = unicodedata.name(ch, "")
    first = name.split(" ", 1)[0]
    if first == "HANGUL":  # only whole syllables are words; lone jamo are laughter and typing (ㅋㅋㅋ, ㅇㅇ)
        return "HANGUL" if name.startswith("HANGUL SYLLABLE") else ""
    return "KANA" if first in ("HIRAGANA", "KATAKANA") else first


def words_by_script(text: str) -> dict[str, list[str]]:
    """The words of ``text`` per writing system, in order. Links, addresses, @names, digits and emoji are left out."""
    out: dict[str, list[str]] = {}
    word, script = [], ""
    for ch in NOT_TEXT_RE.sub(" ", text[:MAX_CHARS]) + " ":
        s = _script(ch)
        if s != script and word:
            out.setdefault(script, []).append("".join(word))
            word = []
        if s:
            word.append(ch)
        script = s
    return out


def enough(script: str, words: list[str]) -> bool:
    """Whether these words are enough text to tell a language from."""
    letters = sum(len(w) for w in words)
    if script in DENSE:
        return letters >= 5 or (len(words) >= 2 and letters >= 4)
    if len(words) < 3 or letters < 10:
        return False
    # A few words that each start with a capital are a name ("Kim Min Su"), not a sentence.
    return not (len(words) <= 4 and all(w[:1].isupper() and w[1:].islower() for w in words))


def detect(text: str, languages: tuple[str, ...]) -> Found:
    """The language of one message among ``languages``; UNKNOWN when there is too little text or the detector is
    not sure."""
    found: list[tuple[int, str, float]] = []
    for script, words in words_by_script(text or "").items():
        if not enough(script, words):
            continue
        values = engine.confidences(" ".join(words), languages)
        if values and values[0][1] >= MIN_CONFIDENCE:
            found.append((sum(len(w) for w in words) * (3 if script in DENSE else 1), values[0][0], values[0][1]))
    if not found:
        return UNKNOWN
    found.sort(key=lambda f: -f[0])
    codes = tuple(dict.fromkeys(code for _, code, _ in found))
    confidence = round(min(value for _, _, value in found), 4)
    if len(codes) == 1:
        return Found(codes[0], (), confidence)
    return Found(MIXED, codes, confidence)
