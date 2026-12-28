"""Words of a reading for the common-origin check, without text that many unrelated documents carry.

Signatures, contact lines, confidentiality notices, page headers and standard contract clauses are left out before
anything is compared, so two items never look related because of them. Every word keeps its place in the reading.
Pure functions: nothing here reads the database.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

SHINGLE = 10  # weight of one word run: five words, or ten Hangul/Han/Kana characters
MAX_PRINTS = 512
PARAGRAPH_WORDS = 150

_CJK = "\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u9fff\uac00-\ud7a3"
CJK = re.compile(f"[{_CJK}]")
TOKEN = re.compile(rf"[{_CJK}]|[^\W_{_CJK}]+")
HYPHEN = re.compile(r"[^\W\d_]{2,}-\s*$")

NOTICE = re.compile(
    r"intended (?:solely |only |exclusively )*(?:for|recipient)"
    r"|(?:e-?mail|message|communication|transmission|fax)\b[^.]{0,120}\b(?:confidential|privileged)"
    r"|(?:confidential|privileged)[^.]{0,80}\b(?:e-?mail|message|communication|transmission)"
    r"|confidentiality (?:notice|caution)|received (?:this|it)[^.]{0,60}(?:in error|by mistake)"
    r"|not the (?:intended|named) (?:recipient|addressee)|(?:notify|advise|contact) the sender"
    r"|unauthori[sz]ed (?:use|review|disclosure|distribution|dissemination|copying)"
    r"|consider the environment|(?:scanned|checked) (?:for|by)[^.]{0,40}virus|virus[- ]free"
    r"|originated (?:from )?outside|external (?:e-?mail|sender)|do not click|unsubscribe|all rights reserved"
    r"|avis de confidentialit|destinataire (?:vis|pr[ée]vu)|re[çc]u[^.]{0,40}par erreur"
    r"|본\s*(?:이메일|메일|전자우편|메시지|메세지)|(?:수신인|수신자)[^.]{0,30}(?:아닌|아니)"
    r"|잘못\s*(?:수신|전송|전달|발송|받)|무단[^.]{0,20}(?:복사|복제|배포|전재|공개|유출|사용)|발신\s*전용"
    r"|수신\s*거부|기밀\s*(?:정보|사항)|환경을\s*(?:위해|생각)", re.I)
CLAUSE = re.compile(
    r"entire agreement|govern(?:ed|ing)\b[^.]{0,60}\blaws?\b|severab|in (?:any number of )?counterparts|force majeure"
    r"|successors and (?:permitted )?assigns|time is of the essence|further assurances|no waiver|waiver of any"
    r"|headings (?:are|in this)|준거법|관할\s*법원|불가항력|완전\s*합의|분리\s*가능|신의\s*성실", re.I)
CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+\.\w|https?://|www\.|\+?\d[\d ().-]{7,}\d|\b[A-Z]\d[A-Z] ?\d[A-Z]\d\b"
    r"|^\W*(?:tel|fax|phone|mobile|cell|direct|office|e-?mail|t|f|m)\s*[:.]"
    r"|^\W*(?:전화|팩스|휴대폰|휴대전화|이메일|주소|홈페이지)\s*[:.]?", re.I)
SENT_FROM = re.compile(r"^\W*(?:sent from (?:my|mail)|get outlook for|envoy[ée] de mon|나의 .{1,20}에서 보냄|.{1,20}에서 보냄\W*$)", re.I)
SIGN_OFF = re.compile(
    r"^\W*(?:(?:with )?(?:kind|best|warm|many|kindest|warmest)?\s*(?:regards|thanks|wishes)|thank you|sincerely"
    r"|yours (?:truly|sincerely|faithfully|very truly)|very truly yours|sincerely yours|cheers|cordialement|bien à vous"
    r"|감사\s*합니다|감사\s*드립니다|고맙습니다)\W*$|^.{1,20}\s(?:드림|올림|배상)\W*$", re.I)
PAGE_OF = re.compile(r"\b(?:page|p\.?|pg\.?)\s*\d+(?:\s*(?:of|/)\s*\d+)?", re.I)
PAGE_NO = re.compile(r"^\W*(?:page|p\.?|pg\.?)?\s*#+\s*(?:(?:of|/)\s*#+)?\W*$", re.I)


@dataclass(frozen=True)
class Line:
    text: str
    block: int
    start: int  # offset of ``text`` in the block
    page: int | None = None


@dataclass(frozen=True)
class Token:
    norm: str
    weight: int
    block: int
    start: int
    end: int


def lines_of(block_id: int, text: str, page: int | None = None) -> list[Line]:
    out, at = [], 0
    for raw in text.splitlines(keepends=True):
        out.append(Line(raw.rstrip("\r\n"), block_id, at, page))
        at += len(raw)
    return out


def norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def word_count(text: str) -> float:
    return sum(1 if CJK.match(t) else 2 for t in TOKEN.findall(text)) / 2


def tokens(lines: list[Line]) -> list[Token]:
    out: list[Token] = []
    joined = False
    for index, line in enumerate(lines):
        found = list(TOKEN.finditer(line.text))
        if joined and found:
            last = out.pop()
            first = found.pop(0)
            out.append(Token(last.norm + norm(first.group()), 2, last.block, last.start, last.end))
        for m in found:
            out.append(Token(norm(m.group()), 1 if CJK.match(m.group()) else 2, line.block,
                             line.start + m.start(), line.start + m.end()))
        following = lines[index + 1].text.lstrip() if index + 1 < len(lines) else ""
        joined = bool(found and following[:1].islower() and HYPHEN.search(line.text))
    return out


def weight(items) -> int:
    return sum(t.weight for t in items)


def shingles(items: list[Token]) -> list[int | None]:
    """A hash for the word run starting at each token (None where fewer words are left)."""
    out: list[int | None] = []
    end = total = 0
    for i, token in enumerate(items):
        while end < len(items) and total < SHINGLE:
            total += items[end].weight
            end += 1
        if total < SHINGLE:
            out.append(None)
        else:
            raw = "\x1f".join(t.norm for t in items[i:end]).encode()
            out.append(int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), "big", signed=True))
        total -= token.weight
    return out


def mask_of(prints) -> int:
    """The sampling step ``sample`` used, read back from its result: samples of different sizes stay comparable."""
    step = 1
    if len(prints) < 64:
        return step  # never thinned out: too few to have been over the limit
    while step < 1 << 20 and all(h % (step * 2) == 0 for h in prints):
        step *= 2
    return step


def sample(hashes) -> list[int]:
    kept = {h for h in hashes if h is not None}
    step = 1
    while len(kept) > MAX_PRINTS:
        step *= 2
        kept = {h for h in kept if h % step == 0}
    return sorted(kept)


# ------------------------------------------------------------------ leaving out shared wording


def _subtract(lines: list[Line], spans: list[tuple[int, int]]) -> list[Line]:
    """``lines`` without the given ranges of their newline-joined text."""
    out, at = [], 0
    for line in lines:
        end = at + len(line.text)
        pieces, cursor = [], at
        for s, e in spans:
            s, e = max(s, at), min(e, end)
            if s < e:
                if cursor < s:
                    pieces.append((cursor, s))
                cursor = max(cursor, e)
        if cursor < end or not line.text:
            pieces.append((cursor, end))
        out += [Line(line.text[a - at:b - at], line.block, line.start + a - at, line.page) for a, b in pieces]
        at = end + 1
    return out


def _without_notices(paragraph: list[Line]) -> list[Line]:
    text = "\n".join(line.text for line in paragraph)
    flat = text.replace("\n", " ")
    if not (NOTICE.search(flat) or CLAUSE.search(flat)):
        return paragraph
    sentences = [m.span() for m in re.finditer(r"[^.!?。]+(?:[.!?。]+|$)", flat)]
    hits = [s for s in sentences if NOTICE.search(flat[slice(*s)]) or CLAUSE.search(flat[slice(*s)])]
    if word_count(flat) <= PARAGRAPH_WORDS and hits and (len(hits) > 1 or hits[0] == sentences[0]):
        return []
    return _subtract(paragraph, hits)


def _without_page_furniture(lines: list[Line]) -> list[Line]:
    """Drop headers and footers printed on several pages, and page numbers."""
    pages: dict[int, list[int]] = {}
    for i, line in enumerate(lines):
        if line.page is not None and line.text.strip():
            pages.setdefault(line.page, []).append(i)
    edge = {i for rows in pages.values() for i in rows[:4] + rows[-4:]}
    keys = {i: PAGE_OF.sub("#", " ".join(norm(lines[i].text).split())) for i in edge}
    seen = Counter(key for page in pages.values() for key in {keys[i] for i in page if i in keys})
    need = max(2, (len(pages) + 1) // 2)
    return [line for i, line in enumerate(lines)
            if i not in edge or not (PAGE_NO.match(re.sub(r"\d+", "#", keys[i])) or seen[keys[i]] >= need)]


def _without_signatures(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    tail = 0
    for line in lines:
        words = word_count(line.text)
        if line.text.rstrip() == "--":
            break  # the signature mark: everything after it is a signature
        if not line.text.strip():
            out.append(line)
            continue
        if SIGN_OFF.match(line.text):
            tail = 10
            continue
        if tail and words <= 8:
            tail -= 1
            continue
        tail = 0
        if SENT_FROM.match(line.text) or (words <= 14 and CONTACT.search(line.text)):
            continue
        out.append(line)
    return out


def clean(lines: list[Line]) -> list[Line]:
    lines = _without_signatures(_without_page_furniture(lines))
    out: list[Line] = []
    paragraph: list[Line] = []
    for line in [*lines, None]:
        if line is not None and line.text.strip():
            paragraph.append(line)
            continue
        out += _without_notices(paragraph)
        paragraph = []
        if line is not None:
            out.append(line)
    return out
