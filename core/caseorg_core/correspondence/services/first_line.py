"""The first real sentence of a message, for its row in the correspondence list. Worked out from the stored text parts
each time, never stored. No AI.

Only the sender's own words: greetings, "external sender" banners and "Sent from my…" lines are passed over, and
nothing from a quoted or forwarded message is ever shown as if this sender had said it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

from django.db.models import OuterRef, Subquery
from django.db.models.functions import Substr

from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from ..models import EmailMessage
from .ingest import TEXT_PROFILE

READ = 1000  # characters read from the start of each part
LONGEST = 160
FORWARDED = "Forwarded without a message"

_I = re.IGNORECASE
_FORWARD_SUBJECT = re.compile(r"^\s*(?:re\s*:\s*)*(?:fwd?|전달)\s*:", _I)
# Another person's message starts here, in forms the import may have left in this sender's own part.
_OTHERS_WORDS = re.compile(
    r"^\s*(?:-{2,}.*(?:original message|forwarded message|원본 메시지|원본 메일|전달된 메시지|전달된 메일).*"
    r"|begin forwarded message\s*:?|(?:from|보낸 사람|보낸사람)\s*:.*|on\s.{1,300}\swrote:|.{1,200}님이 작성(?:한 메시지)?\s*:?)\s*$",
    _I)
_NOTHING_SAID = re.compile(
    r"^\s*(?:[-_=*~#─━—–•.\s]+|>.*|\[(?:cid|image)\s*:[^\]]*\]|sent from (?:my|mail for|outlook|yahoo)\b.*|get outlook for\b.*"
    r"|.{0,30}에서 보냄|(?:external|ext)(?: (?:e-?mail|sender|message))?\W*|\W*external (?:e-?mail|sender|message)\W*)$", _I)
_TAG = re.compile(r"^\s*[\[(*]+\s*(?:external|ext)(?: (?:e-?mail|sender))?\s*[\])*]+\s*", _I)
_BANNER = re.compile(
    r"\boriginated (?:from )?outside\b|\bfrom outside (?:of )?(?:the|your|our) organi[sz]ation\b"
    r"|\b(?:do not|don't) (?:click|open)\b.*\b(?:links?|attachments?)\b|\b(?:exercise|use) caution\b|\bbe cautious\b"
    r"|\byou don't often (?:get|receive) e-?mail from\b|\blearn why this is important\b|^\W*external (?:e-?mail|sender)\b"
    r"|외부에서 (?:발송|수신|보낸)|외부 ?(?:메일|발신)", _I)
_HELLO = r"(?:hi|hello|hey|dear|greetings|good (?:morning|afternoon|evening|day))"
_GREETING = re.compile(
    rf"^\s*(?:{_HELLO}(?:\s+[\w.,'’&/(){{}}-]+){{0,8}}?\s*[,!:;–—-]+|{_HELLO}(?:\s+[\w'’-]+){{0,2}}\s*\.?"
    r"|to whom it may concern\W*|안녕하(?:세요|십니까|신지요)\s*[.,!]*|안녕하(?:세요|십니까)[.,!]?\s*[^.?!]{1,20}(?:님|입니다)\s*[.,!]*"
    r"|\S[^.?!]{0,25}(?:님|귀하|님께|귀중)\s*[.,!:]*)\s*$", _I)
_ABBREVIATION = re.compile(r"(?:^|\s|\()(?:mr|mrs|ms|dr|no|nos|st|vs?|re|pp?|para|approx|inc|ltd|co|e\.g|i\.e|[ap]\.m|[a-z])\.$", _I)
_END = re.compile(r"[.!?…。？！]+[\"'”’)]*(?=\s|$)")


def _sentences(text: str) -> Iterable[str]:
    start = 0
    for end in _END.finditer(text):
        piece = text[start:end.end()]
        if _ABBREVIATION.search(piece):
            continue
        yield piece.strip()
        start = end.end()
    if text[start:].strip():
        yield text[start:].strip()


def _short(text: str) -> str:
    if len(text) <= LONGEST:
        return text
    cut = text[:LONGEST - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[LONGEST // 2:] else cut).rstrip(" ,;:") + "…"


def _said(parts: Iterable[str]) -> Iterable[tuple[bool, str]]:
    """``(is a greeting, sentence)`` for each sentence the sender wrote in ``parts`` (their own text, in order)."""
    paragraph: list[str] = []
    lines = [line for part in parts for line in [*part.splitlines(), ""]]
    for line in [*lines, ""]:
        line = _TAG.sub("", " ".join(line.split()))
        others = bool(_OTHERS_WORDS.match(line))
        if line and not others and not _NOTHING_SAID.match(line):
            if _GREETING.match(line) and not paragraph:
                yield True, line
            else:
                paragraph.append(line)
            continue
        for sentence in _sentences(" ".join(paragraph)):
            if _GREETING.match(sentence):
                yield True, sentence
            elif not _BANNER.search(sentence):
                yield False, sentence
        if others:
            return
        paragraph.clear()


def own_sentences(parts: Iterable[str]) -> Iterable[str]:
    """Every sentence the sender wrote, without greetings, banners or anyone else's words."""
    return (sentence for greeting, sentence in _said(parts) if not greeting)


def first_line(parts: Iterable[str]) -> str:
    """The first sentence the sender wrote in ``parts``, or the greeting when there is nothing else, or ""."""
    hello = ""
    for greeting, sentence in _said(parts):
        if not greeting:
            return _short(sentence)
        hello = hello or sentence
    return _short(hello)


def newest_runs(version_ids: Iterable[int]) -> dict[int, int]:
    """``{version id: its newest finished mail-text run}``. The text of a finished run never changes."""
    return dict(ExtractionRun.objects.filter(version__in=set(version_ids), profile=TEXT_PROFILE, status=ExtractionRun.Status.READY)
                .order_by("version_id", "-generation").distinct("version_id").values_list("version_id", "pk"))


def run_text(run_ids: Iterable[int], read: int = READ) -> dict[int, list[str]]:
    """``{run id: the sender's own text parts, in order}``, ``read`` characters of each. The caller has checked that
    every message may be read."""
    own: dict[int, list[str]] = defaultdict(list)
    for run_id, text in (
        SourceBlock.objects.filter(run__in=set(run_ids), geometry__segment="body").order_by("run_id", "order")
        .annotate(start=Substr("text", 1, read)).values_list("run_id", "start")
    ):
        own[run_id].append(text)
    return own


def current_text_run():
    """Only the latest published mail reading can supply a preview or a body search hit."""
    latest = (ExtractionRun.objects.filter(version=OuterRef("run__version"), profile=TEXT_PROFILE,
                                           status=ExtractionRun.Status.READY)
              .order_by("-generation").values("pk")[:1])
    return Subquery(latest)


def first_lines(messages: Iterable[EmailMessage]) -> dict[int, str]:
    """``{message id: first line}`` with one query. ``messages`` must already be ones the case may read: the text is
    that of their own ``native_version``. A message that could not be read has none."""
    messages = [m for m in messages if m.native_version_id]
    if not messages:
        return {}
    own: dict[int, list[str]] = defaultdict(list)
    for version_id, text in (
        SourceBlock.objects.filter(run__version__in={m.native_version_id for m in messages}, geometry__segment="body",
                                   run=current_text_run())
        .order_by("run__version_id", "order").annotate(start=Substr("text", 1, READ))
        .values_list("run__version_id", "start")
    ):
        own[version_id].append(text)
    out = {}
    for m in messages:
        line = first_line(own.get(m.native_version_id, []))
        if (not line and m.parse_status == EmailMessage.ParseStatus.PARSED
                and _FORWARD_SUBJECT.match(m.correspondence.subject)):
            line = FORWARDED
        out[m.pk] = line
    return out
