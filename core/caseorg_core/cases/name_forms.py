"""How recorded names are compared with text. Pure functions: no database, no Django.

Shared by the chat name scan and the document mention matcher so both find the same recorded names the same way.

- **Korean** names: honorifics and kinship words are taken off a recorded name (서연씨 → 서연), and in the text
  the name must not follow another Hangul letter (so 서연 is not found inside 김서연) but may be followed by
  anything (서연이가, 서연씨, 서연 언니).
- **Other** names: whole words, any case, any spacing between the words. A title in front of a recorded name
  (Mr, Ms, Dr …) is taken off. Names shorter than three letters (two for Korean) are left out.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

HONORIFICS = ("선생님", "변호사님", "사장님", "대표님", "부장님", "과장님", "팀장님", "어머님", "아버님", "언니", "오빠",
              "누나", "선배", "이모", "고모", "삼촌", "님", "씨")
TITLES = re.compile(r"^(?:mr|mrs|ms|miss|mx|dr|prof)\.?\s+", re.IGNORECASE)
HANGUL = re.compile(r"[가-힣]")
LATIN_WORD = r"A-Za-z0-9_À-ɏ"
MAX_TERMS = 2000


def compared(value: str) -> str:
    """The form a name is compared in: NFC, single spaces, case-folded, without a title or honorific."""
    value = " ".join(unicodedata.normalize("NFC", value or "").split())
    value = TITLES.sub("", value)
    if HANGUL.search(value):
        for word in HONORIFICS:  # longest first in the list, so 선생님 goes before 님
            if value.endswith(word) and len(value) - len(word) >= 2:
                value = value[: -len(word)].rstrip()
                break
    return value.casefold()


def folded(value: str) -> str:
    """A name as matched in text: NFC, case-folded, single spaces. Unlike ``compared`` it is idempotent, and it equals
    the ``compared`` form for any name the dictionary offered, so it is the form a stored decision keeps."""
    return " ".join(unicodedata.normalize("NFC", value or "").casefold().split())


def long_enough(term: str) -> bool:
    if HANGUL.search(term):
        return len(term.replace(" ", "")) >= 2
    return len(re.sub(r"\W", "", term)) >= 3


def term_pattern(terms: Iterable[str], limit: int = MAX_TERMS) -> re.Pattern | None:
    """One pattern finding any of the compared terms; longer terms win where two could match at one place."""
    parts = []
    for term in sorted(set(terms), key=lambda t: (-len(t), t))[:limit]:
        body = r"\s+".join(re.escape(w) for w in term.split())
        if HANGUL.search(term):
            parts.append(rf"(?<![가-힣]){body}")
        else:
            parts.append(rf"(?<![{LATIN_WORD}]){body}(?![{LATIN_WORD}])")
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None
