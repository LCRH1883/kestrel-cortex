"""Reading an order's text for "Find in the order": its paragraphs, a date written in them, and who must act.

Pure functions, no database and no AI. AI only says which of these paragraphs require something, and offers a short
sentence. The words, page, paragraph, date and person always come from here, so AI cannot change them.

- Words are whole paragraphs, sentences or lettered items as printed. A lettered item keeps the words that lead into it,
  and a paragraph that runs over a page keeps both parts. ``GAP`` stands between two such parts.
- A date is copied only when the words give one day, with its year, as the day to act by or on. Nothing is counted: for
  "within 14 days of service" the words themselves are kept as what starts the time.
- A person is named only when the words that say who must act are one party's recorded name or only role.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from caseorg_core.ai.services.mention_candidates import find_dates, find_names
from caseorg_core.citations.quote_check import MATCHES, check_quote
from caseorg_legal.register.paragraph_detect import PAGE_MARK_RE

from .order_paragraphs import numbered, reasons_style

GAP = " … "
MAX_WORDS = 4000

_ACT = (r"shall|must|will|(?:is|are)\s+(?:(?:hereby|further)\s+)?(?:(?:ordered|directed|required|forbidden)\s+)?to|(?:is|are)\s+not\s+to|"
        r"(?:is|are|be)\s+(?:(?:and\s+(?:they\s+are|he\s+is|she\s+is|it\s+is|is|are)\s+)?hereby\s+)?(?:restrained|prohibited|enjoined)\s+from")
_ACTS = re.compile(rf"\b(?:{_ACT})\b", re.I)
_MORE_TIME = re.compile(r"\btime\s+(?:limited\s+)?(?:for|to)\b.{0,200}?\b(?:is|are|be)\s+(?:hereby\s+)?(?:extended|enlarged)\b", re.I | re.S)
# "the Plaintiff do pay": the older way of ordering.
_DO = re.compile(r"\bdo(?=,?\s)(?!\s+(?:not|so)\b)", re.I)
_I_ORDER = re.compile(r"\bI\s+(?:(?:hereby|also|further|therefore|would)\s+)*(?:order|direct|require)\b")
# "Defendant to give copies by May 19": a note of what was ordered.
_NOTE = re.compile(r"^\W*(?:the\s+)?(?:[\w.'’&-]+\s+){1,4}(?:not\s+)?to\s+(?!be\b)[a-z]{2,}", re.I)
# What someone else said or wrote is not what the court orders. A quotation may run over several numbered lines.
_QUOTED = re.compile(r"(?<!\w)\"(?=\S)[^\"]{1,1500}\"(?!\w)|“[^”]{1,1500}”")
_REPORTED = re.compile(r"\b(?:provides?|states?|stated|says?|said|requires?|submits?|submitted|argues?|argued|swears?|swore|claims?|claimed|"
                       r"contends?|contended|alleges?|alleged|wrote|told\s+\S+(?:\s+\S+)?)\s+(?:\w+\s+)?that\b", re.I)
_COURT = re.compile(r"\b(?:the|this|a)\s+court\s*$", re.I)
# "a tenant must give notice": in reasons, what the law or a contract asks of everyone.
_ANYONE = re.compile(r"(?:^\W*|[,;:]\s*|\bthat\s+)an?\s+[^,;:]*$", re.I)
# Leave lets somebody do something. With an "and" there may be more in the same words, so AI is asked.
_LEAVE = re.compile(r"\b(?:(?:have|has|be\s+given|is\s+given|be\s+granted|is\s+granted)\s+leave|leave\s+(?:is|be)\s+(?:hereby\s+)?"
                    r"(?:granted|given)|(?:be|is|are)\s+at\s+liberty)\b", re.I)
_CONDITION = re.compile(r"\b(?:if|unless|until|upon|once|when|after|provided|should|in\s+the\s+event)\b|^\W*on\b", re.I)
_ITEM = re.compile(r"(?:(?<=[\n:;,])|(?<=\band)|(?<=\bor))\s*\(([a-z])\)\s+")
_LEADS = re.compile(rf"(?:\b(?:{_ACT}|do)(?:\s+(?:not|each|also|forthwith|immediately))*|\bthat)\s*[:,]?\s*$", re.I)
_SENTENCE = re.compile(r"(?<=[.;!?])(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bMrs\.)(?<!\bNo\.)(?<!\bLtd\.)(?<!\bInc\.)(?<!\bCorp\.)"
                       r"(?<!\bCo\.)(?<!\ba\.m\.)(?<!\bp\.m\.)\s+(?=[A-Z])")
_ORDERS = re.compile(r"\b(?:(?:AND\s+)?TH(?:IS|E)\s+(?:HONOU?RABLE\s+)?COURT\s+(?:(?:DOTH|DOES|HEREBY|FURTHER|ALSO)\s+)*(?:ORDERS?|DIRECTS?)\b|"
                     r"(?:AND\s+)?IT\W{1,3}IS\s+(?:(?:HEREBY|FURTHER|ALSO)\s+)*(?:ORDERED|DIRECTED)\b)", re.I)
_TITLE = re.compile(r"^[ \t]*(?:[A-Z][\w'’()/-]*[ \t]+){0,6}(?:ORDER|Order|O R D E R|DIRECTIONS|Directions|INJUNCTION|DECREE|Decree)\b"
                    r"[^.\n]{0,60}$", re.M)
_REASONS = re.compile(r"^[^.\n]{0,40}\b(?:REASONS|Reasons|ENDORSEMENT|Endorsement|RULING|Ruling)\b[^.\n]{0,60}$", re.M)
_END = re.compile(r"^\s*(?:THE FOLLOWING PARTIES APPROVE|APPROVED AS TO FORM|SIGNATURE OF|BY THE COURT\b|(?-i:DATED|Dated)\s+(?:this|the|at)\b|ENDORSEMENTS? ATTACHED|"
                  r"_{5,})", re.I | re.M)

_CLOCK = (r"(?:\d{1,2}(?:\s*[:.]\s*[0-5]\d)?\s*[ap]\.?\s*m\.?|(?:[01]?\d|2[0-3]):[0-5]\d(?:\s+hours)?|"
          r"(?:12\s+)?noon|midnight|(?:the )?end of (?:the )?day|(?:the )?close of business)")
_WEEKDAY = r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+)"
_DAY_LEAD = rf"(?:{_WEEKDAY})?(?:the\s+)?"
_TO_DATE = r"(?:up )?to(?: and including)?"
_DUE = re.compile(rf"\b(?:by(?: the (?:same )?deadline of)?|on or before|(?:no|not) later than|(?:extended|enlarged) {_TO_DATE})\s+"
                  rf"(?:{_CLOCK},?\s+(?:on\s+)?)?{_DAY_LEAD}$", re.I)
_ON = re.compile(rf"\bon\s+{_DAY_LEAD}$", re.I)
_FRONT = re.compile(rf"^\s*(on|from)\s+{_DAY_LEAD}$", re.I)
_DIRECT = re.compile(
    r"^,?\s+(?:the\s+(?:plaintiff|defendant|applicant|claimant|respondent|petitioner)|"
    r"(?-i:[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+){0,3}))\s+"
    r"(?:must|shall|(?:is|are)\s+(?:ordered|directed)\s+to)\s+", re.I)
_ACCESS = re.compile(rf"\b(?:permit|allow|grant)\s+[^.;:]{{0,120}}\baccess\b[^.;:]{{0,100}}\bat {_CLOCK}\s+on\s+{_DAY_LEAD}$", re.I)
_IS_DUE = re.compile(r"\b(?:is|are)\s+due\s+(?:by|on)\b", re.I)
_GOES = re.compile(r"\b(?:attend|appear|bring|give|deliver|produce|provide|exchange|return|vacate|inspect|pay|file|serve|send|"
                   r"surrender|transfer|unlock|"
                   r"sit for (?:his|her|their|a|the) deposition|submit to (?:an|the) examination)\b", re.I)
_PARTICIPANT = (r"(?:(?:by|to|from) (?:the (?:claimant|applicant|plaintiff|defendant|petitioner|respondent)|"
                r"(?-i:[A-Z][\w'’-]+(?: [A-Z][\w'’-]+){0,3})) (?=on\b|at\b))?")
_PAST = re.compile(rf"\b(?:made|dated|sworn|affirmed|filed|signed|pronounced|given|heard|issued|entered|delivered|served|passed|"
                   rf"demanded|requested|received|sent|recorded|created|exchanged|downloaded|taken|captured|written|posted|"
                   rf"paid|transferred|produced(?: by mistake| in error)?)\s+"
                   rf"{_PARTICIPANT}(?:at {_CLOCK}\s+)?(?:(?:on|as of|in)\s+)?{_DAY_LEAD}$", re.I)
# "Produce the log for the hours between ... on [date]" identifies the records.
# A separate "by [date]" still gives a deadline, even in the same sentence.
_RECORD_DATE = re.compile(
    rf"\b(?:(?:logs?|records?|recordings?|footage|messages?|emails?|calls?|images?|videos?)\s+"
    rf"(?:(?:for|covering|recorded|sent|received|made|taken)\s+)?(?:the (?:hours|period) )?"
    rf"(?:between|from)\s+{_CLOCK}\s+(?:and|to|until)\s+{_CLOCK},?|"
    rf"(?:of|about|regarding|relating to)\s+(?:the\s+)?(?:accident|collision|incident|transaction|meeting|events?|calls?))"
    rf"\s+on\s+{_DAY_LEAD}$", re.I)
_EXTENDS = re.compile(rf"\b(?:extends|enlarges) {_TO_DATE}\s+$", re.I)
_PERFORMANCE = re.compile(r"^\s+the time (?:for|to)\b", re.I)
# The older way to write a day: "the 25th day of June 2027".
_DAY_OF = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\s+day\s+of\s+(?=[A-Z][a-z]+\.?,?\s+\d{4}\b)", re.I)
_TO_BE = re.compile(rf"\b(?:(?:to|shall|must|will)\s+be\s+(?:filed|delivered|served|produced|returned|sent|paid|exchanged|transferred)|"
                    rf"payments? (?:to|shall|must|will) be made)\s+{_PARTICIPANT}(?:at {_CLOCK}\s+)?on\s+{_DAY_LEAD}$", re.I)
_FIRST_PAYMENT = re.compile(r"\bpay\b[^.;:]{1,150}\bper (?:week|month|year),?\s+(?:commencing|starting|beginning)\s+$", re.I)
_SINGLE_QUOTED = re.compile(r"(?<!\w)'(?=\S)[^']{1,1500}'(?!\w)|‘[^’]{1,1500}’(?!\w)")
_SCAN_MARK = re.compile(r"\b(by|on|before|later|than|day|of|be)[.‘’'](?=\s)|(?<=\s)[‘’'](?=[A-Z])", re.I)
_ALTERNATIVE = re.compile(r"\s*(?:or|and|to|through|[-–—])\s*", re.I)
_COUNTED = re.compile(
    r"\b(?:within\s+)?(?:[a-z-]+\s+\(\d{1,4}\)|\d{1,4}|one|two|three|seven|ten|fourteen|twenty-one|thirty|sixty|ninety)\s+"
    r"(?:clear\s+|calendar\s+|business\s+|working\s+)?(?:days?|weeks?|months?)(?:['’]s?)?"
    r"(?:\s+(?:of|after|from|before|following|prior to)\b[^.;:]*)?", re.I)
_WITHIN = re.compile(r"^(?:within\b)|\b(?:of|after|from|before|following|prior to)\b", re.I)

_ROLES = {"plaintiff": "plaintiff", "defendant": "defendant", "petitioner": "petitioner", "respondent": "respondent",
          "third party": "third_party"}
_ROLE = re.compile(r"\b(?:the\s+)?(plaintiff|defendant|petitioner|respondent|third\s+party)\b", re.I)
_BEFORE_WHO = re.compile(r"(?:^(?:and\b)?|\bthat|\bthen|,|[.;:])\s*(?:the\s+)?(?:said\s+)?$", re.I)
# After the person in "that Martin vacate the Property". Only verbs orders use: in "the plaintiff counsel deliver" the
# next word is no verb, and it is not the plaintiff who must act.
_PLAIN_VERB = re.compile(
    r"\s+(?:to\s+)?(?:(?:forthwith|immediately|also|then|each)\s+)?(?:account|advise|allow|amend|answer|appear|arrange|attend|cause|"
    r"cease|complete|comply|confirm|continue|cooperate|deliver|deposit|destroy|disclose|exchange|execute|file|give|grant|hold|"
    r"inform|keep|maintain|make|notify|obtain|pay|permit|post|prepare|preserve|produce|provide|refrain|refund|release|remove|repair|"
    r"repay|reply|return|sell|send|serve|sign|stop|submit|surrender|take|transfer|vacate)\s", re.I)


@dataclass(frozen=True)
class Person:
    """A party of the case. ``party`` is the person or company, ``id`` its place in this case."""

    id: int
    party: int
    role: str


@dataclass(frozen=True)
class Unit:
    """Something an order says that may require something: its words, where they are, and what they give."""

    parts: tuple[tuple[int, str], ...]  # (page, words as printed)
    paragraph: str = ""
    ordered: bool = False  # it stands under the court's own "orders that", so "Martin vacate the house" is an order

    @property
    def words(self) -> str:
        return GAP.join(" ".join(text.split()) for _, text in self.parts)

    @property
    def page(self) -> int:
        return self.parts[-1][0] if len({p for p, _ in self.parts}) > 1 and _is_item(self) else self.parts[0][0]


def _is_item(unit: Unit) -> bool:
    """A lettered item is where its own words are, not where the words that lead into it are."""
    return "(" in unit.paragraph


# ------------------------------------------------------------------ what it says


def units(pages: list[tuple[int, str]]) -> list[Unit]:
    """What the order says, one thing at a time, in reading order. Under the court's own "orders that" everything is kept,
    because orders are often written without "shall": "The Property be sold". In reasons, only what sounds like an order is."""
    pages = [(page, _QUOTED.sub(_aside, text)) for page, text in pages]
    ordered = bool(pages) and not reasons_style(pages) and (
        any(_ORDERS.search(text) for _, text in pages)
        or bool(_TITLE.search(pages[0][1])) and not _REASONS.search(pages[0][1]))
    out: list[Unit] = []
    found = numbered(pages)
    if found:
        for paragraph in found:
            text, spans = paragraph.text, paragraph.page_spans
            ended = _END.search(text)
            out += _split(text[: ended.start()] if ended else text, spans, paragraph.label)
    else:
        for page, text in pages:
            ended = _END.search(text)
            text = "\n".join(line for line in text[: ended.start() if ended else None].splitlines()
                             if not PAGE_MARK_RE.match(line))
            starts = [m.start() for m in _ORDERS.finditer(text)]
            if starts:  # what follows an empty line is another thing
                starts = sorted({*starts, *(m.end() for m in re.finditer(r"\n[ \t]*\n\s*(?=\S)", text) if m.end() > starts[0])})
            for start, end in zip(starts, [*starts[1:], len(text)]):
                out += _split(text[start:end], [[0, page]], "")
    out = [replace(u, ordered=ordered) for u in out
           if (len(u.words.split()) > 2 and not _only_leave(u.words) if ordered else _asks(u.words))]
    return [replace(u, parts=tuple((page, _back(text)) for page, text in u.parts)) for u in out if len(u.words) <= MAX_WORDS]


_SHIFT = 0xF0000


def _aside(m: re.Match) -> str:
    """Quoted words as signs that no rule here reads, one for one. ``_back`` gives the words again."""
    return "".join(c if c.isspace() or ord(c) > 0xFFFF else chr(ord(c) + _SHIFT) for c in m[0])


def _back(text: str) -> str:
    return "".join(chr(ord(c) - _SHIFT) if _SHIFT <= ord(c) <= _SHIFT + 0xFFFF else c for c in text)


def _asks(text: str) -> bool:
    """Whether the court itself may be telling someone to do something here."""
    if _MORE_TIME.search(text) or _I_ORDER.search(text) or _NOTE.search(text):
        return True
    for act in _ACTS.finditer(text):
        before = _SENTENCE.split(text[: act.start()])[-1]
        if not _REPORTED.search(before) and not _COURT.search(before) and not _ANYONE.search(before):
            return True
    return False


def _only_leave(text: str) -> bool:
    return bool(_LEAVE.search(text)) and not (_ACTS.search(text) or _DO.search(text) or re.search(r"\band\b", text, re.I))


def _split(text: str, spans: list, label: str) -> list[Unit]:
    def unit(*ranges, paragraph=label):
        parts = [p for start, end in ranges for p in _by_page(text, spans, start, end)]
        return Unit(tuple(parts), paragraph)

    items, wanted = [], "a"
    for m in _ITEM.finditer("\n" + text):
        if m.group(1) == wanted:
            items.append((m.start() - 1 if m.start() else 0, m.end() - 1, wanted))
            wanted = chr(ord(wanted) + 1)
    if items and _leads(text[: items[0][0]]):
        ends = [start for start, _, _ in items[1:]] + [len(text)]
        return [unit((0, items[0][0]), (at, end), paragraph=f"{label}({letter})" if label else f"({letter})")
                for (_, at, letter), end in zip(items, ends)]
    # Two sentences that each require something are two things.
    cuts = [0, *(m.start() for m in _SENTENCE.finditer(text)), len(text)]
    sentences = [(a, b) for a, b in zip(cuts, cuts[1:]) if _ACTS.search(text[a:b]) or _IS_DUE.search(text[a:b])]
    if items:
        return [unit((0, len(text)))]
    return [unit(part) for a, b in (sentences if len(sentences) > 1 else [(0, len(text))]) for part in _each(text, a, b)]


def _each(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """"Lee must reply by May 1, 2027 and Northgate must answer by June 1, 2027" is two things, each with its own day."""
    whole = text[start:end]
    acts = list(_ACTS.finditer(whole))
    if len(acts) == 2 and not _CONDITION.search(whole):
        between = list(re.finditer(r"\band\s+(?=(?:the\s+)?[\w.'’ -]{2,60}$)", whole[acts[0].end(): acts[1].start()].rstrip()))
        if between:
            cut = acts[0].end() + between[-1].start()
            if due(whole[:cut]).day and due(whole[cut:]).day:
                return [(start, start + cut), (start + cut, end)]
    return [(start, end)]


def _leads(text: str) -> bool:
    """Whether each item is a thing of its own: "Northgate shall: (a) keep …", also with the time in between, but not
    "shall give particulars of: (a) …"."""
    if _LEADS.search(text):
        return True
    text = text.rstrip(" \t\n:,")
    ends = [m.start for m in find_dates(text) if m.end == len(text)]
    counted = [m.start() for m in _COUNTED.finditer(text) if m.end() == len(text)]
    if not ends and not counted:
        return False
    before = text[: min(ends + counted)]
    if lead := _DUE.search(before):
        before = before[: lead.start()]
    return bool(_LEADS.search(before))


def _by_page(text: str, spans: list, start: int, end: int) -> list[tuple[int, str]]:
    out = []
    for i, (at, page) in enumerate(spans):
        stop = spans[i + 1][0] if i + 1 < len(spans) else len(text)
        piece = text[max(start, at): min(end, stop)].strip()
        if piece:
            out.append((page, piece))
    return out


def in_order(words: str, page: int, pages: list[tuple[int, str]]) -> bool:
    """Whether the words are written in this order, word for word, and at least one part of them on this page."""
    if not words.strip() or not pages:
        return False
    seen = set()
    for part in words.split(GAP.strip()):
        where = {number for number, text in pages if part.strip() and check_quote(part.strip(), text).status == MATCHES}
        if not where:
            return False
        seen |= where
    return page in seen


# ------------------------------------------------------------------ the date


@dataclass(frozen=True)
class Due:
    day: str = ""  # YYYY-MM-DD
    starts: str = ""  # what starts the time, in the order's own words
    ask: bool = False  # a date is written that only a person can settle


def _date_text(words: str) -> str:
    """Tolerate stray scan punctuation, without changing any digit or supplying a missing date part."""
    text = _SCAN_MARK.sub(r"\1", words)
    text = re.sub(r"(?<=\d)\s*,\s*(?=\d{4}\b)", ", ", text)
    return _DAY_OF.sub(r"\1 ", text)


def due(words: str) -> Due:
    """The day these words give to act by or on. Copied, never counted."""
    # An earlier order or a quoted instruction can contain its own dates and relative periods.
    masked = _SINGLE_QUOTED.sub(_aside, _QUOTED.sub(_aside, words))
    text = _date_text(masked)
    days, unsure, other = set(), False, False
    dates = sorted(find_dates(text), key=lambda m: m.start)
    for i, m in enumerate(dates):
        before = text[: m.start]
        by, on = _DUE.search(before), _ON.search(before)
        if on and _RECORD_DATE.search(before):
            continue
        passive = on and _TO_BE.search(before)
        if _PAST.search(before) and not passive:
            continue
        extension = _EXTENDS.search(before) and _PERFORMANCE.match(text[m.end:])
        sentence = _SENTENCE.split(before)[-1]
        front = _FRONT.match(before)
        direct = front and _DIRECT.match(text[m.end:])
        # "From" can start a period. Only take it for an immediate stop.
        immediate = False
        if direct and not _COUNTED.search(text, m.end):
            after = text[m.end + direct.end():]
            immediate = front[1].lower() == "on" or re.match(r"(?:cease|stop|discontinue)\b", after, re.I)
        action = immediate or on and (passive or _IS_DUE.search(sentence) or _GOES.search(sentence) or _ACCESS.search(before))
        if by or extension or _FIRST_PAYMENT.search(before) or action:
            another = i + 1 < len(dates) and _ALTERNATIVE.fullmatch(text[m.end:dates[i + 1].start])
            if m.precision == "day" and len(m.readings) == 1 and not another:
                days.add(m.readings[0])
            else:
                unsure = True
        else:
            other = True
    if unsure or len(days) > 1:
        return Due(ask=True)
    if days:
        return Due(day=days.pop())
    counted = next((words[m.start():m.end()] for m in _COUNTED.finditer(masked) if _WITHIN.search(m.group(0))), "")
    if counted:
        return Due(starts=" ".join(counted.split()).strip(" ,")[:200])
    return Due(ask=other)


def written(day: str, words: str) -> bool:
    """Whether the words give this very day, with its year."""
    return any(m.precision == "day" and m.readings == (day,) for m in find_dates(_date_text(words)))


# ------------------------------------------------------------------ who


def who(words: str, names: dict[str, tuple[int, ...]], people: Iterable[Person], ordered: bool = False) -> int | None:
    """The one party these words say must act, or None. ``names``: recorded name -> the people who have it. ``ordered``:
    the words stand under "orders that", so "Martin vacate the house" says it too."""
    people = list(people)
    m = re.search(r"\btime\s+(?:limited\s+)?for\s+(.{1,160}?)\s+to\b", words, re.I | re.S)
    more_time = m if m and _MORE_TIME.search(words) else None
    acts = min(filter(None, (_ACTS.search(words), _DO.search(words))), key=lambda m: m.start(), default=None)
    if more_time:
        subject = "that " + more_time.group(1)
    elif acts:
        subject = words[: acts.start()]
    elif ordered:
        subject = _plain_subject(words, names)
    else:
        return None
    subject = subject.rstrip(" ,")
    named = [n for n in find_names(subject, names) if subject[n.end:].strip(" ,.") == ""]
    role = [r for r in _ROLE.finditer(subject) if subject[r.end():].strip(" ,") == ""]
    if named and _part_of_another(named[-1], names):
        return None
    if named:
        found = {p.id: p for p in people if p.party in named[-1].candidates}
        before = subject[: named[-1].start]
        said = [r for r in _ROLE.finditer(before) if before[r.end():].strip(" ,") == ""]
        if said:
            found = {i: p for i, p in found.items() if p.role == _role(said[-1])}
            before = before[: said[-1].start()]
        if len({p.party for p in found.values()}) != 1 or not _BEFORE_WHO.search(before):
            return None
        return min(found)
    if role:
        found = [p for p in people if p.role == _role(role[-1])]
        if len(found) == 1 and _BEFORE_WHO.search(subject[: role[-1].start()]):
            return found[0].id
    return None


def _plain_subject(words: str, names) -> str:
    """The words up to the first person or role that a plain verb follows: "that Martin" in "that Martin vacate …"."""
    ends = [n.end for n in find_names(words, names)] + [m.end() for m in _ROLE.finditer(words)]
    first = min(ends, default=0)
    # A longer name may start with a shorter one or with the role.
    end = next((e for e in sorted(ends) if _PLAIN_VERB.match(words, e) and e - first < 80), 0)
    return words[:end]


def _part_of_another(name, names: dict[str, tuple[int, ...]]) -> bool:
    """"Moreau" when the case also has another Moreau: it does not say which one."""
    word = re.compile(rf"(?<!\w){re.escape(name.term)}(?!\w)")
    return any(set(ids) - set(name.candidates) and word.search(term) for term, ids in names.items())


def _role(m: re.Match) -> str:
    return _ROLES[" ".join(m.group(1).casefold().split())]


# ------------------------------------------------------------------ the short sentence


_NOT = re.compile(r"\b(?:not|never|no|neither|nor|without|cannot|except|unless|forbidden|prohibited|enjoined|restrained)\b|n['’]t\b", re.I)
_DEPENDENT = re.compile(r"\b(?:if|unless|upon|once|when|provided|until|pending|except|in the event)\b", re.I)
_DESCRIPTION_ROLE = re.compile(r"\b(?:applicant|claimant|registrar|clerk|counsel|witness)\b", re.I)
_PRONOUN = {"he": "he", "him": "he", "his": "he", "she": "she", "her": "she", "hers": "she"}
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
MAX_SHORT = 160


def _without_dates(text: str) -> str:
    """Without "by 20 October 2026" and the like: the date has its own field."""
    text = re.sub(r"\s+(?:by|on|before)\s+(?:a|the)\s+(?:specific|specified|certain|set|given|stated)\s+(?:date|day)\b", "", text)
    for m in reversed(find_dates(text)):
        before = text[: m.start]
        lead = _DUE.search(before) or _ON.search(before)
        if lead:
            text = before[: lead.start()].rstrip(" ,") + text[m.end:]
    return text


def _pronouns(text: str) -> set[str]:
    return {_PRONOUN[w] for w in re.findall(r"[a-z]+", text.casefold()) if w in _PRONOUN}


def _same_subject(text, words, names):
    """Do not turn a recipient into the person who must act in the short description."""
    def actors(line):
        act = _ACTS.search(line)
        before = line[:act.start()] if act else _plain_subject(line, names)
        roles = {_role(m) for m in _ROLE.finditer(before)}
        roles.update(m[0].casefold() for m in _DESCRIPTION_ROLE.finditer(before))
        return roles, {n.candidates for n in find_names(before, names)}

    roles, people = actors(text)
    original_roles, original_people = actors(words)
    return roles <= original_roles and people <= original_people


def short(sentence: str, words: str, names: dict[str, tuple[int, ...]]) -> str:
    """AI's short sentence when nothing in it contradicts the words, else the start of the words themselves."""
    text = _without_dates(" ".join(str(sentence or "").split()).strip(" \"'“”"))
    here = set(_NUMBER.findall(_without_dates(words)))
    people = {n.candidates for n in find_names(words, names)}
    good = (
        8 <= len(text) <= MAX_SHORT and bool(_NOT.search(text)) == bool(_NOT.search(words))
        and bool(_DEPENDENT.search(text)) == bool(_DEPENDENT.search(words))
        and set(_NUMBER.findall(text)) <= here and {n.candidates for n in find_names(text, names)} <= people
        and not find_dates(text) and _pronouns(text) <= _pronouns(words) and _same_subject(text, words, names)
    )
    if good:
        return text[0].upper() + text[1:]
    if len(words) <= MAX_SHORT:
        return words
    return words[:MAX_SHORT].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
