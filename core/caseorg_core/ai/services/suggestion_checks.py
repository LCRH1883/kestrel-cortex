"""What might be wrong with a waiting suggestion: fixed sentences filled from the case's records and the file's words.

No AI writes or picks these lines, nothing is stored, and no check accepts, changes or rejects anything. They are worked
out each time a suggestion is shown, so a new version of a file or a merged person changes the answer at once.

``findings(user, proceeding, subjects)`` answers for a whole list in a fixed number of queries. A product module that
has checks of its own calls ``run``, adds its results, and passes them all to ``settle``.

Every check answers *found*, *nothing* or *not run*. "It compared the dates" is only said of a check that really ran.
Passages are read again here through ``documents.scope`` and ``review.policy``. A suggestion with a source this person
cannot see gets no answer at all, and a version that is hidden here is never named or counted.
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from django.db.models import Q

from caseorg_core.ai.models import Proposal, Snippet
from caseorg_core.cases.name_forms import MAX_TERMS, folded
from caseorg_core.cases.name_rejections import dictionary
from caseorg_core.citations import quote_check
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.ocr_review import UNCHECKED_KINDS
from caseorg_core.citations.services import current_ready_runs
from caseorg_core.documents import scope as doc_scope
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy

from . import suggestion_dates, suggestion_numbers
from .mention_candidates import MAX_TEXT, find_names

WARNING, NOTE = "warning", "note"  # look before accepting; useful to know
FOUND, NOTHING, NOT_RUN = "found", "nothing", "not_run"
LONGEST = 80  # characters of a name or wording repeated in a sentence
# (code, "en" or "ko"): checks that read words and were wrong too often in that language. They count as not run there.
# Measured with tests/integration/qualify_suggestion_checks.py, which fails when this list does not agree.
# The date checks are on since 2026-12-25, each after a set by somebody who had not seen the code (the fixtures' README).
# ``number_missing`` goes by the language of the original; both passed the third such set (English originals 94 of 95 right,
# Korean ones 90 of 94). Changing how numbers are read needs a new set before the change ships.
OFF: frozenset[tuple[str, str]] = frozenset()


@dataclass(frozen=True)
class Wording:
    """One check: its place in the list, its exact words, and what it compares ("" when it compares nothing)."""

    code: str
    order: int  # leaves gaps for the checks of product modules
    level: str
    short: str
    text: str
    compares: str = ""


QUOTE_UNCHECKED = Wording("quote_unchecked", 1, WARNING, "Quote not compared.",
                          "The app could not compare these words with the document. Open it and look for them.", "quote")
DATE_NOT_IN_WORDS = Wording("date_not_in_words", 7, WARNING, "Date not in the words.",
                            "The date {date} is not written in the quoted words. Check where it comes from.", "dates")
DATE_NO_YEAR = Wording("date_no_year", 8, WARNING, "Year not in the words.",
                       "The words give {day_month} but no year. Check the year {year}.", "dates")
DATE_TWO_WAYS = Wording("date_two_ways", 9, WARNING, "Date can be read two ways.",
                        "“{written}” can mean {first} or {second}.", "dates")
NEWER_VERSION = Wording("newer_version", 11, WARNING, "Newer version.",
                        "{label} has a newer version. This suggestion uses version {version}.", "version")
NEW_READING = Wording("new_reading", 12, WARNING, "Text read again.",
                      "The text of this file was read again after this passage was taken. Check the words.", "version")
SAME_NAME = Wording("same_name", 13, WARNING, "Same name.",
                    "{count} records in this case have the name “{name}”. Check which one is meant.", "names")
NUMBER_MISSING = Wording("number_missing", 18, WARNING, "Number missing.",
                         "The original has {numbers}. The translation does not.", "numbers")
SCAN_UNSURE = Wording("scan_unsure", 14, WARNING, "Hard to read.",
                      "The computer was not sure of some letters here. Compare the words with the picture of the page.",
                      "scan")
QUOTE_CORRECTED = Wording("quote_corrected", 20, NOTE, "Quote corrected.",
                          "AI copied the words with small differences. The document's own words are shown.", "quote")
SCAN = Wording("scan", 21, NOTE, "Read from a scan.",
               "The computer read this text from a picture of the page. Compare names, dates and amounts with the page.",
               "scan")
NO_DATE = Wording("no_date", 26, NOTE, "No date.", "The event will be added without a date.")
NO_SOURCE = Wording("no_source", 27, NOTE, "No source named.", "AI did not say which document this comes from.")


@dataclass(frozen=True)
class Check:
    code: str
    level: str
    short: str
    text: str
    order: int


@dataclass(frozen=True)
class Result:
    wording: Wording
    state: str
    check: Check | None = None


@dataclass(frozen=True)
class Findings:
    found: tuple[Check, ...]  # in the order shown: warnings, then notes
    compared: tuple[str, ...]  # quote, dates, names, scan, version: only what every one of its checks could look at
    skipped: tuple[str, ...] = ()  # what a check could not look at, so that "nothing found" is not said of it


@dataclass(frozen=True)
class Subject:
    """A waiting suggestion as the list already shows it to this person."""

    key: str
    title: str = ""
    citations: tuple[dict, ...] = ()
    day: str = ""  # the date it would save, YYYY-MM-DD
    wants_day: bool = False
    wants_source: bool = False
    words_from_file: bool = False  # the quotes were taken from the file, not written by an AI
    translation: str = ""  # the text of a translation; ``citations`` then names its document and page
    language: str = ""  # translated into


# ------------------------------------------------------------------ what to check


# Kinds that rest on a document. The others show their source, or need none.
_WANT_SOURCE = frozenset({Proposal.Kind.CLAIM, Proposal.Kind.POSITION, Proposal.Kind.DRAFT, Proposal.Kind.TASK})
_DAY_FIELD = {Proposal.Kind.EVENT: "date_start", Proposal.Kind.TASK: "due_date",
              Proposal.Kind.REQUIREMENT: "due_date"}


def from_proposal(row: dict, *, words_from_file: bool = False) -> Subject | None:
    """A row of ``proposals.list_proposals``. None when it is decided or a source of it is not available here.

    Pass ``words_from_file`` for a kind whose handler takes the quotes from the file itself: they need no comparing.
    """
    from .proposals import SOURCE_GONE

    if row["status"] != Proposal.Status.PENDING or row["accept_blocked"] == SOURCE_GONE:
        return None
    kind = row["kind"]
    return Subject(
        key=f"proposal:{row['id']}", title=row["title"], citations=tuple(row["citations"]),
        day=str(row["payload"].get(_DAY_FIELD.get(kind, "")) or ""), wants_day=kind == Proposal.Kind.EVENT,
        wants_source=kind in _WANT_SOURCE, words_from_file=words_from_file,
        **({"translation": str(row["payload"].get("text") or ""), "language": str(row["payload"].get("language") or "")}
           if kind == Proposal.Kind.TRANSLATION else {}),
    )


def from_snippet(row: dict) -> Subject | None:
    """A row of ``snippets.list_snippets``. Its words always come from the file."""
    if row["status"] != Snippet.Status.CANDIDATE:
        return None
    return Subject(key=f"snippet:{row['id']}", title=row["explanation"], citations=tuple(row["anchors"]),
                   words_from_file=True)


# ------------------------------------------------------------------ what is known, for the whole list at once


@dataclass
class _Known:
    anchors: dict[int, Anchor] = field(default_factory=dict)
    items: dict[str, int] = field(default_factory=dict)  # label -> item, for sources named without a passage
    versions: dict[int, set[int]] = field(default_factory=dict)  # item -> version numbers visible here
    generations: dict[int, int] = field(default_factory=dict)  # version -> its newest finished reading
    lines: dict[int, list[dict]] = field(default_factory=dict)  # text block -> lines a computer read, with its doubt
    names: dict[str, tuple[int, ...]] = field(default_factory=dict)  # recorded name -> people
    originals: dict[str, str] = field(default_factory=dict)  # translation, by its key -> the text it was made from


def _known(user, proceeding, subjects: list[Subject]) -> _Known:
    cited = [c for s in subjects for c in s.citations]
    anchor_ids = {c["anchor_id"] for c in cited if type(c.get("anchor_id")) is int}
    labels = {c["label"] for c in cited if c.get("anchor_id") is None and isinstance(c.get("label"), str)}
    readable = policy.readable_versions(user, proceeding, doc_scope.all_visible_versions(proceeding), policy.UI)
    known = _Known(names=dictionary(proceeding).index)
    known.anchors = {a.pk: a for a in Anchor.objects.filter(pk__in=anchor_ids, version__in=readable)
                     .select_related("version__evidence_item", "run")}
    items = {a.version.evidence_item_id for a in known.anchors.values()}
    rows = readable.filter(Q(evidence_item__in=items) | Q(evidence_item__label__in=labels)).values_list(
        "evidence_item_id", "evidence_item__label", "number", "evidence_item__proceeding_id", "pk")
    version_ids = {}
    # The case's own item wins over a shared one with the same number, as in ``documents.scope``.
    for item, label, number, home, pk in sorted(rows, key=lambda r: (r[3] != proceeding.pk, r[0])):
        version_ids[item, number] = pk
        known.items.setdefault(label, item)
        known.versions.setdefault(item, set()).add(number)
    texts = [a for a in known.anchors.values() if a.kind == Anchor.Kind.TEXT]
    known.generations = dict(current_ready_runs({a.version_id for a in texts}).values_list("version_id", "generation"))
    blocks = {s["block_id"] for a in texts if _scanned(a) for s in a.segments if s.get("block_id")}
    known.lines = {pk: lines for pk, lines in SourceBlock.objects.filter(pk__in=blocks).values_list(
        "pk", "geometry__pdf_review__lines") if lines}
    known.originals = _originals(subjects, known.items, version_ids)
    return known


def _originals(subjects: list[Subject], items: dict[str, int], version_ids: dict[tuple[int, int], int]) -> dict[str, str]:
    """The newest reading of the page or document each translation was made from. ``version_ids``: only readable ones."""
    wanted = {}
    for s in subjects:
        if s.translation and len(s.citations) == 1:
            cited = s.citations[0]
            version = version_ids.get((items.get(cited.get("label")), cited.get("version")))
            if version:
                wanted[s.key] = (version, cited.get("page"))
    if not wanted:
        return {}
    runs = dict(current_ready_runs({version for version, _ in wanted.values()}).values_list("version_id", "pk"))
    which = Q(pk__in=())
    for version, page in set(wanted.values()):
        which |= Q(run_id=runs.get(version)) if page is None else Q(run_id=runs.get(version), page=page)
    blocks = defaultdict(list)
    for run, page, text in SourceBlock.objects.filter(which).order_by("run_id", "order").values_list("run_id", "page", "text"):
        blocks[run].append((page, text))
    return {key: "\n".join(text for on, text in blocks[runs.get(version)] if page is None or on == page)
            for key, (version, page) in wanted.items()}


def _readable(subject: Subject, known: _Known) -> bool:
    return all(c["anchor_id"] in known.anchors if c.get("anchor_id") is not None else c.get("label") in known.items
               for c in subject.citations)


def _passages(subject: Subject, known: _Known) -> list[Anchor]:
    ids = dict.fromkeys(c["anchor_id"] for c in subject.citations if c.get("anchor_id") is not None)
    return [known.anchors[pk] for pk in ids]


def _words(subject: Subject, known: _Known) -> list[str]:
    """The quoted words and the whole passage they come from. Words that were not found in the file are left out."""
    out = [c["quote"] for c in subject.citations
           if c.get("quote") and c.get("quote_check") != quote_check.NOT_FOUND]
    out += [a.quote for a in _passages(subject, known) if a.quote]
    return [unicodedata.normalize("NFC", text) for text in dict.fromkeys(out)]


# ------------------------------------------------------------------ results


def _cut(value) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= LONGEST else text[: LONGEST - 1].rstrip() + "…"


def found(wording: Wording, **values) -> Result:
    text = wording.text.format(**{name: _cut(value) for name, value in values.items()})
    return Result(wording, FOUND, Check(wording.code, wording.level, wording.short, text, wording.order))


def nothing(wording: Wording) -> Result:
    return Result(wording, NOTHING)


def not_run(wording: Wording) -> Result:
    return Result(wording, NOT_RUN)


def plain_day(day: str | date) -> str:
    """"2024-01-15" as "15 January 2024"."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{day.day} {day:%B} {day.year}"


# ------------------------------------------------------------------ the checks


def _quotes(subject: Subject, known: _Known) -> Iterable[Result]:
    quoted = [c for c in subject.citations if c.get("quote")]
    if subject.words_from_file or not quoted:
        return
    states = {c.get("quote_check") for c in quoted}
    yield nothing(QUOTE_UNCHECKED) if states <= set(quote_check.STATES) else found(QUOTE_UNCHECKED)
    if quote_check.CORRECTED in states:
        yield found(QUOTE_CORRECTED)


def written_day(day: str, words: Iterable[str]) -> Result:
    """Whether the words give this date. For any suggestion that would save one."""
    words = list(words)
    result = read_day(day, words)
    # Without every one of them the dates were not compared, so "nothing found" may not be said either.
    here = suggestion_dates.language("".join(words))
    codes = [result.check.code] if result.check else [w.code for w in (DATE_NOT_IN_WORDS, DATE_NO_YEAR, DATE_TWO_WAYS)]
    return not_run(result.wording) if any((code, here) in OFF for code in codes) else result


def read_day(day: str, words: Iterable[str]) -> Result:
    """The same, also where the check is off: for measuring it."""
    try:
        wanted = date.fromisoformat(day)
    except ValueError:
        return not_run(DATE_NOT_IN_WORDS)
    text = "\n".join(words)
    if not text.strip() or len(text) > MAX_TEXT:
        return not_run(DATE_NOT_IN_WORDS)
    says, values = suggestion_dates.compare(wanted, text)
    if says == suggestion_dates.TWO_WAYS:
        return found(DATE_TWO_WAYS, written=values["written"], first=plain_day(values["first"]),
                     second=plain_day(values["second"]))
    if says == suggestion_dates.NO_YEAR:
        return found(DATE_NO_YEAR, day_month=f"{wanted.day} {wanted:%B}", year=wanted.year)
    if says == suggestion_dates.ABSENT:
        return found(DATE_NOT_IN_WORDS, date=plain_day(wanted))
    return nothing(DATE_NOT_IN_WORDS) if says == suggestion_dates.GIVEN else not_run(DATE_NOT_IN_WORDS)


def _dates(subject: Subject, known: _Known) -> Iterable[Result]:
    if subject.day:
        words = _words(subject, known)
        result = written_day(subject.day, words)
        yield result
        # One date check can speak while the main one is off. The date still does not count as compared then.
        if result.check and (DATE_NOT_IN_WORDS.code, suggestion_dates.language("".join(words))) in OFF:
            yield not_run(DATE_NOT_IN_WORDS)
    elif subject.wants_day:
        yield found(NO_DATE)


def _versions(subject: Subject, known: _Known) -> Iterable[Result]:
    used = {(a.version.evidence_item_id, a.version.evidence_item.label, a.version.number)
            for a in _passages(subject, known)}
    used |= {(known.items[c["label"]], c["label"], c["version"]) for c in subject.citations
             if c.get("anchor_id") is None and type(c.get("version")) is int}
    for item, label, number in sorted(used, key=lambda u: u[1:]):
        newer = max(known.versions[item]) > number
        yield found(NEWER_VERSION, label=label, version=number) if newer else nothing(NEWER_VERSION)


def _readings(subject: Subject, known: _Known) -> Iterable[Result]:
    passages = [a for a in _passages(subject, known) if a.run_id and a.version.kind not in UNCHECKED_KINDS]
    if not passages:
        return
    if any(known.generations.get(a.version_id, 0) > a.run.generation for a in passages):
        yield found(NEW_READING)
    elif all(a.version_id in known.generations for a in passages):
        yield nothing(NEW_READING)
    else:
        yield not_run(NEW_READING)


def _names(subject: Subject, known: _Known) -> Iterable[Result]:
    texts = [t for t in (unicodedata.normalize("NFC", subject.title), *_words(subject, known)) if t.strip()]
    if not known.names or not texts or any(len(t) > MAX_TEXT for t in texts):
        yield not_run(SAME_NAME)
        return
    shared = [name for name, people in known.names.items() if len(people) > 1]
    several = {}
    for text in texts:
        # The full matcher keeps a shared name out of a longer name that belongs to one person. It is the slow part.
        if any(name in folded(text) for name in shared):
            for mention in find_names(text, known.names):
                if len(mention.candidates) > 1:
                    several.setdefault(mention.term, mention)
    for mention in several.values():
        yield found(SAME_NAME, count=len(mention.candidates), name=mention.written)
    if not several:
        yield nothing(SAME_NAME) if len(known.names) <= MAX_TERMS else not_run(SAME_NAME)


def missing_numbers(original: str, translation: str, language: str) -> Result:
    """Whether the numbers of a text are in its translation, also where the check is off: for measuring it."""
    if max(len(original), len(translation)) > MAX_TEXT:
        return not_run(NUMBER_MISSING)
    says, missing = suggestion_numbers.compare(original, translation, language)
    if says == suggestion_numbers.MISSING:
        return found(NUMBER_MISSING, numbers=" and ".join(filter(None, (", ".join(missing[:-1]), missing[-1]))))
    return nothing(NUMBER_MISSING) if says == suggestion_numbers.ALL_THERE else not_run(NUMBER_MISSING)


def _numbers(subject: Subject, known: _Known) -> Iterable[Result]:
    if subject.translation:
        original = known.originals.get(subject.key, "")
        off = (NUMBER_MISSING.code, suggestion_dates.language(original)) in OFF
        yield not_run(NUMBER_MISSING) if off else missing_numbers(original, subject.translation, subject.language)


def _scanned(anchor: Anchor) -> bool:
    return anchor.origin in (Anchor.Origin.OCR, Anchor.Origin.MIXED)


def _unsure(anchor: Anchor, known: _Known) -> bool:
    """A line of the passage the computer doubted and nobody has corrected since."""
    return any(
        line.get("uncertain") and "reviewed_from" not in line
        and line["start"] < segment["end"] and line["end"] > segment["start"]
        for segment in anchor.segments for line in known.lines.get(segment.get("block_id"), ())
    )


def _scan(subject: Subject, known: _Known) -> Iterable[Result]:
    passages = [a for a in _passages(subject, known) if a.kind == Anchor.Kind.TEXT]
    if any(_unsure(a, known) for a in passages):
        yield found(SCAN_UNSURE)
    elif any(_scanned(a) for a in passages):
        yield found(SCAN)
    elif passages:
        yield nothing(SCAN)


def _source(subject: Subject, known: _Known) -> Iterable[Result]:
    if subject.wants_source and not subject.citations:
        yield found(NO_SOURCE)


_CHECKS = (_quotes, _dates, _versions, _readings, _names, _numbers, _scan, _source)


def run(user, proceeding, subjects: Iterable[Subject | None]) -> dict[str, list[Result]]:
    """The results of every check, by suggestion. A suggestion with a source that is hidden here is left out."""
    subjects = [s for s in subjects if s is not None]
    if not subjects:
        return {}
    known = _known(user, proceeding, subjects)
    return {s.key: [result for check in _CHECKS for result in check(s, known)]
            for s in subjects if _readable(s, known)}


def settle(results: Iterable[Result]) -> Findings:
    """The lines to show, in order, and what was compared."""
    checks, states = {}, defaultdict(set)
    for result in results:
        if result.check:
            checks.setdefault((result.check.code, result.check.text), result.check)
        if result.wording.compares:
            states[result.wording.compares].add(result.state)
    return Findings(tuple(sorted(checks.values(), key=lambda c: c.order)),
                    tuple(sorted(name for name, seen in states.items() if NOT_RUN not in seen)),
                    tuple(sorted(name for name, seen in states.items() if NOT_RUN in seen)))


def findings(user, proceeding, subjects: Iterable[Subject | None]) -> dict[str, Findings]:
    return {key: settle(results) for key, results in run(user, proceeding, subjects).items()}
