"""Read and score the synthetic matching sets in tests/fixtures/matching-sets. No Django, no database.

The sets are plain text so that a person can check them. Every scenario is marked dev or holdout. Rules and models are
tuned on dev only; holdout is for a final measurement, and its misses are never printed.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "matching-sets"
LANGUAGES = ("en", "ko")
SPLITS = ("dev", "holdout")
DOCUMENTS = frozenset({"email", "chat", "letter", "affidavit", "report", "minutes"})
DIRECTIONS = {"S": "supports", "C": "contradicts", "U": "unclear"}
DECISIVE = ("supports", "contradicts")
KINDS = frozenset({"adjacent", "thread", "cross"})
# Types that count only when the app marks the suggestion in the same way. Any other type is an ordinary event.
MARKS = frozenset({"missed", "ongoing", "notyet", "document", "ambiguous"})
NOT_EVENTS = frozenset({"plan", "deadline", "negated", "condition", "question", "notevent"})


class SetError(ValueError):
    """A line in a set file cannot be read."""


@dataclass(frozen=True)
class Passage:
    document: str
    by: str
    on: date
    text: str


@dataclass(frozen=True)
class Pair:
    id: str
    lang: str
    split: str
    fact: str
    passage: Passage
    expected: str
    trap: str = ""


@dataclass(frozen=True)
class Combination:
    id: str
    lang: str
    split: str
    kind: str
    fact: str
    passages: tuple[Passage, ...]
    needed: tuple[int, ...]  # positions in ``passages``
    shows_fact: bool
    trap: str = ""


@dataclass(frozen=True)
class When:
    """The days a date can mean. ``None`` is open-ended. An undated event has neither end."""

    start: date | None = None
    end: date | None = None
    about: bool = False
    mark: str = ""  # one of MARKS: what the day is, when it is not the day of an ordinary event

    @property
    def dated(self) -> bool:
        return bool(self.start or self.end)

    def allows(self, other: When) -> bool:
        """True when this says no more than ``other`` does: same days or wider, and not surer."""
        if not (self.dated and other.dated) or (other.about and not self.about) or self.mark != other.mark:
            return False
        starts = self.start is None or (other.start is not None and self.start <= other.start)
        ends = self.end is None or (other.end is not None and self.end >= other.end)
        return starts and ends


@dataclass(frozen=True)
class Dated:
    id: str
    lang: str
    split: str
    document: str
    on: date
    text: str
    events: tuple[tuple[str, When], ...] = ()
    reason: str = ""


@dataclass
class Tally:
    offered: int = 0
    right: int = 0
    wider: int = 0
    wrong: int = 0
    expected: int = 0
    found: int = 0
    asked: int = 0  # offers that leave the day open and ask which of two it is
    misses: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # expected and not found

    @property
    def precision(self) -> float | None:
        return self.right / self.offered if self.offered else None

    @property
    def recall(self) -> float | None:
        return self.found / self.expected if self.expected else None


def _lines(path: Path):
    """Yield (heading fields, line number, line) for each content line."""
    heading: list[str] | None = None
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("= "):
            heading = line[2:].split()
            if len(heading) < 2 or heading[1] not in SPLITS:
                raise SetError(f"{path.name}:{number}: a heading is '= id dev' or '= id holdout'.")
            yield heading, number, None
        elif heading is None:
            raise SetError(f"{path.name}:{number}: a line comes before the first heading.")
        else:
            yield heading, number, line


def _fields(path: Path, number: int, line: str, count: int) -> list[str]:
    parts = [part.strip() for part in line.split("|", count - 1)]
    if len(parts) != count or not all(parts):
        raise SetError(f"{path.name}:{number}: expected {count} parts separated by '|'.")
    return parts


def _day(path: Path, number: int, written: str) -> date:
    try:
        return date.fromisoformat(written)
    except ValueError as exc:
        raise SetError(f"{path.name}:{number}: {written!r} is not a date.") from exc


def _passage(path: Path, number: int, document: str, by: str, on: str, text: str) -> Passage:
    if document not in DOCUMENTS:
        raise SetError(f"{path.name}:{number}: unknown document {document!r}.")
    return Passage(document, by, _day(path, number, on), text)


def pairs(lang: str, root: Path = ROOT, prefix: str = "") -> list[Pair]:
    path, rows, fact, count = root / f"{prefix}direction_{lang}.txt", [], "", 0
    for heading, number, line in _lines(path):
        if line is None:
            fact, count = "", 0
            continue
        if line.startswith("T |"):
            fact = _fields(path, number, line, 2)[1]
            continue
        label, document, by, on, text = _fields(path, number, line, 5)
        label, _, trap = label.partition(":")
        if not fact or label not in DIRECTIONS or (label == "U") != bool(trap):
            raise SetError(f"{path.name}:{number}: use S, C or U:trap after a T line.")
        count += 1
        rows.append(Pair(f"{heading[0]}.{count}", lang, heading[1], fact,
                         _passage(path, number, document, by, on, text), DIRECTIONS[label], trap))
    return rows


def _combined_passage(path, number, document, by, on, text):
    """Keep line breaks in synthetic logs while storing one passage per fixture line."""
    return _passage(path, number, document, by, on, text.replace(r"\n", "\n"))


def combinations(lang: str, root: Path = ROOT, prefix: str = "") -> list[Combination]:
    """Each scenario gives one combination that shows the fact and one near miss with a single passage swapped."""
    path, scenarios = root / f"{prefix}passages_{lang}.txt", []
    for heading, number, line in _lines(path):
        if line is None:
            if len(heading) != 3 or heading[2] not in KINDS:
                raise SetError(f"{path.name}:{number}: name the kind: adjacent, thread or cross.")
            scenarios.append({"heading": heading, "fact": "", "passages": [], "needed": [], "swap": None})
            continue
        scenario = scenarios[-1]
        if line.startswith("T |"):
            scenario["fact"] = _fields(path, number, line, 2)[1]
        elif line.startswith("N:"):
            label, place, *rest = _fields(path, number, line, 6)
            place = int(place) - 1
            if not 0 <= place < len(scenario["needed"]):
                raise SetError(f"{path.name}:{number}: there is no P number {place + 1}.")
            scenario["swap"] = (label[2:], scenario["needed"][place], _combined_passage(path, number, *rest))
        else:
            label, *rest = _fields(path, number, line, 5)
            if label not in ("P", "D"):
                raise SetError(f"{path.name}:{number}: use T, P, D or N:trap.")
            if label == "P":
                scenario["needed"].append(len(scenario["passages"]))
            scenario["passages"].append(_combined_passage(path, number, *rest))
    rows = []
    for scenario in scenarios:
        (name, split, kind), needed, swap = scenario["heading"], tuple(scenario["needed"]), scenario["swap"]
        if not scenario["fact"] or not 2 <= len(needed) <= 4 or swap is None:
            raise SetError(f"{path.name}: {name} needs a fact, 2 to 4 P lines and one N line.")
        trap, place, passage = swap
        swapped = [passage if i == place else p for i, p in enumerate(scenario["passages"])]
        rows.append(Combination(name, lang, split, kind, scenario["fact"], tuple(scenario["passages"]), needed, True))
        rows.append(Combination(f"{name}.near", lang, split, kind, scenario["fact"], tuple(swapped), needed, False, trap))
    return rows


def _period(written: str) -> tuple[date, date]:
    parts = [int(part) for part in written.split("-")]
    if len(parts) == 1:
        return date(parts[0], 1, 1), date(parts[0], 12, 31)
    if len(parts) == 2:
        return date(*parts, 1), date(*parts, calendar.monthrange(*parts)[1])
    return date(*parts), date(*parts)


def when(written: str) -> When:
    if written == "undated":
        return When()
    word, _, rest = written.partition(" ")
    if rest:
        start, end = _period(rest)
        try:
            return {"about": When(start, end, about=True), "before": When(None, end), "after": When(start, None)}[word]
        except KeyError as exc:
            raise SetError(f"{written!r} is not a date.") from exc
    first, _, last = written.partition("..")
    return When(_period(first)[0], _period(last or first)[1])


def readings(written: str) -> When:
    """"2026-03-04/2026-04-03": a day that can be read in two ways, which the app must leave open."""
    first, _, second = written.partition("/")
    if not second:
        raise SetError(f"{written!r} needs two readings.")
    low, high = sorted((date.fromisoformat(first.strip()), date.fromisoformat(second.strip())))
    return When(low, high, mark="ambiguous")


def suggested(value: dict, *, mark: str = "") -> When:
    """The app's own date fields as the days they can mean. ``mark``: what the suggestion says the day is."""
    return replace(_suggested(value), mark=mark)


def _suggested(value: dict) -> When:
    if value.get("precision") not in ("day", "month", "year") or not value.get("date_start"):
        return When()
    size = {"day": 10, "month": 7, "year": 4}[value["precision"]]
    start, end = _period(value["date_start"][:size])
    if value.get("date_end"):
        end = _period(value["date_end"][:size])[1]
    qualifier = value.get("date_qualifier")
    if qualifier in ("before", "after"):
        return When(None, end) if qualifier == "before" else When(start, None)
    return When(start, end, about=qualifier == "about")


def dated(lang: str, root: Path = ROOT, prefix: str = "") -> list[Dated]:
    path, rows, count = root / f"{prefix}chronology_{lang}.txt", [], 0
    for heading, number, line in _lines(path):
        if line is None:
            count = 0
            continue
        document, on, expected, text = _fields(path, number, line, 4)
        if document not in DOCUMENTS:
            raise SetError(f"{path.name}:{number}: unknown document {document!r}.")
        events, reason = [], ""
        if expected.startswith("none:"):
            reason = expected[5:]
            if reason not in NOT_EVENTS:
                raise SetError(f"{path.name}:{number}: unknown reason {reason!r}.")
        else:
            for part in expected.split(";"):
                kind, _, written = part.strip().rpartition("=")
                try:
                    value = readings(written) if kind == "ambiguous" else when(written)
                    events.append((kind or "event", replace(value, mark=kind if kind in MARKS else "")))
                except (SetError, ValueError) as exc:
                    raise SetError(f"{path.name}:{number}: {written!r} is not a date.") from exc
        count += 1
        rows.append(Dated(f"{heading[0]}.{count}", lang, heading[1], document, _day(path, number, on), text,
                          tuple(events), reason))
    return rows


def score_directions(rows: list[tuple[Pair, str]]) -> dict[str, Tally]:
    """``actual`` is supports, contradicts or anything else, which counts as no direction."""
    tallies: dict[str, Tally] = {}
    for pair, actual in rows:
        decisive = actual in DECISIVE
        groups = ["all", pair.lang, f"{pair.lang} {pair.passage.document}", f"{pair.lang} {pair.expected}"]
        if pair.trap:
            groups.append(f"trap {pair.trap}")
        for group in groups:
            tally = tallies.setdefault(group, Tally())
            tally.offered += decisive
            tally.right += decisive and actual == pair.expected
            tally.wrong += decisive and actual != pair.expected
            tally.expected += pair.expected in DECISIVE
            tally.found += decisive and actual == pair.expected
        if decisive and actual != pair.expected:
            tallies["all"].misses.append(f"{pair.id}: {actual}, should be {pair.trap or pair.expected}")
    return tallies


def score_combinations(rows: list[tuple[Combination, list[frozenset[int]]]]) -> dict[str, Tally]:
    """``offered`` holds the passage positions of every combination the app put together."""
    tallies: dict[str, Tally] = {}
    for item, offered in rows:
        wanted = frozenset(item.needed)
        hit = item.shows_fact and wanted in offered
        wrong = len(offered) - hit
        for group in ("all", item.lang, item.kind, f"{item.lang} {item.kind}"):
            tally = tallies.setdefault(group, Tally())
            tally.offered += len(offered)
            tally.right += hit
            tally.wrong += wrong
            tally.expected += item.shows_fact
            tally.found += hit
        if wrong:
            tallies["all"].misses.append(f"{item.id}: {wrong} wrong ({item.trap or 'not the needed passages'})")
    return tallies


def score_dates(rows: list[tuple[Dated, list[When]]]) -> dict[str, Tally]:
    """A date is right when it says no more than the source does. Undated suggestions are neither right nor wrong."""
    tallies: dict[str, Tally] = {}

    def group_of(name: str) -> Tally:
        return tallies.setdefault(name, Tally())

    for item, suggestions in rows:
        for kind in MARKS:  # how each marked type did, apart from the totals
            wanted = [event for _, event in item.events if event.mark == kind]
            given = [value for value in suggestions if value.mark == kind and value.dated]
            hits = 0
            for value in given:
                if match := next((event for event in wanted if value == event or value.allows(event)), None):
                    wanted.remove(match)
                    hits += 1
            for name in ((f"{item.lang} type {kind}",) if wanted or given else ()):
                tally = group_of(name)
                tally.offered += len(given)
                tally.right += hits
                tally.wrong += len(given) - hits
                tally.expected += hits + len(wanted)
                tally.found += hits
        left = [event for _, event in item.events if event.dated]
        dated_ones = [value for value in suggestions if value.dated]
        exact = wider = 0
        for value in list(dated_ones):
            if value in left:
                left.remove(value)
                dated_ones.remove(value)
                exact += 1
        for value in list(dated_ones):
            match = next((event for event in left if value.allows(event)), None)
            if match is not None:
                left.remove(match)
                dated_ones.remove(value)
                wider += 1
        groups = ["all", item.lang, f"{item.lang} {item.document}"]
        groups.append(f"none {item.reason}" if item.reason else f"{item.lang} events")
        for group in groups:
            tally = tallies.setdefault(group, Tally())
            tally.offered += exact + wider + len(dated_ones)
            tally.right += exact + wider
            tally.wider += wider
            tally.wrong += len(dated_ones)
            tally.expected += sum(event.dated for _, event in item.events)
            tally.found += exact + wider
        if dated_ones:
            tallies["all"].misses.append(f"{item.id}: {len(dated_ones)} wrong ({item.reason or 'date'}): {item.text[:70]}")
        if left:
            tallies["all"].missing.append(f"{item.id}: {', '.join(event.mark or 'event' for event in left)}: {item.text[:90]}")
    return tallies
