"""Stable normalization for comparing pinned source text; migration 0006 uses version 1."""

from hashlib import sha256
import re
from unicodedata import normalize


MAX_PASSAGES = 512
SENTENCE_BREAK = re.compile(r'''(?<=[.!?])[”’"')]?\s+|(?<=[。！？])\s*''')
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
QUOTATION = re.compile(r'''"[^"]{24,2000}"|“[^”]{24,2000}”|«[^»]{24,2000}»|「[^」]{24,2000}」''')


def normalized_text(value):
    return " ".join(normalize("NFC", value).split())


def reading_digest_v1(pages):
    # Captures bound the reading at one million characters. Preserve case, punctuation and word boundaries.
    text = normalized_text("\n".join(pages))
    return sha256(text.encode("utf-8")).hexdigest() if text else ""


def _substantial(text):
    letters = {c for c in text if c.isalnum()}
    if len(letters) < 8:
        return False
    if sum(c.isalnum() for c in text) >= 48:
        return True
    # A sentence in Chinese, Japanese or Korean can contain fewer characters for the same detail.
    return sum("\u3040" <= c <= "\u30ff" or "\u3400" <= c <= "\u9fff" or "\uac00" <= c <= "\ud7af" for c in text) >= 24


def _segments(page):
    for paragraph in PARAGRAPH_BREAK.split(page):
        yield from paragraph.splitlines()
        text = normalized_text(paragraph)
        for quoted in QUOTATION.finditer(text):
            yield quoted.group()[1:-1]
        yield from SENTENCE_BREAK.split(text)
        yield text


def passage_digests_v1(pages):
    digests = set()
    for page in pages:
        for segment in _segments(page):
            text = normalized_text(segment).strip('"“”«»「」')
            if len(text) >= 24 and _substantial(text):
                digests.add(sha256(text.encode("utf-8")).hexdigest())
                if len(digests) == MAX_PASSAGES:
                    return sorted(digests)
    return sorted(digests)
