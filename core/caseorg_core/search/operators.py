"""Query operators for ordinary search.

``parse(q, known_kinds)`` splits a query into free text and filters. ``select(...)`` turns the filters into the set of
result keys (``kind:id`` as search.service builds them) this proceeding may see; search.service then keeps only results
inside that set, or, with no free text, lists the set itself (``listing``). Everything here is plain database reads: no
model, no network, and it works with every AI profile turned off.

Operators (``name:value``; a value with spaces is quoted, e.g. ``person:"Example Company"``):

=======================  =========================================================================================
``kind:<kind>``          Only results of that kind (``event``, ``claim``, ``proposition``, ``inference`` …; also
                         ``allegation``, ``prop``, ``step``, ``item``, ``passage``, ``note``). Several are or-ed; they
                         narrow the ``kinds`` parameter, never widen it.
``case:<code>``          This proceeding's code: no effect. Any other code matches nothing (search covers one
                         proceeding; it never reaches into another).
``claim:<local id>``     The allegation, its pleaded paragraphs, its arguments, events linked to it, propositions
                         linked to it or its elements (not rejected) and shown reasoning steps that conclude on it, one
                         of its elements, or sit in one of its arguments.
``incident:<local id>``  The incident, its member events and propositions about those events (not rejected).
``event:<id>``           That event (``event:12``; the opaque reference used by the analysis tools).
``person:<name>``        A person or organisation of this case by name or alias: see search.people_filter.
``date:<when>``          A day, month, year or range (``2025-03-14``, ``2025-03``, ``2025``, ``2025-03..2025-05``,
                         ``2025-03..``); ``before:`` and ``after:`` include the date given. ``date:occurrence`` and
                         ``date:statement`` choose which date the others mean: see search.dates.
``has:gap``              Records with a current gap (search.record_filters): the proposition, reasoning step, event
                         or evidence item a gap points at, and every allegation a gap is recorded against. With
                         ``element:``, only gaps recorded against that element.
``has:shared-source``    Evidence recorded as coming from the same source as other evidence shown here.
``review:proposed``      Propositions and shown reasoning steps whose review status is proposed.
``review:reviewed``      Propositions and shown reasoning steps that someone has reviewed.
``element:<label>``      ``pattern:<id>``, ``relation:<kind>``, ``binder:<title>`` with ``page:<n>``: the product's
                         records (``record_filters``, ``operator_keys``).
=======================  =========================================================================================

Filters are and-ed (intersection). ``-name:value`` or ``NOT name:value`` leaves the selected records out. With
``relation:``, a ``claim:`` or ``element:`` says whose links are meant, so it is not intersected again.

A word that is not an operator, or one of the older operators with a value it does not take (``has:typo``), stays in the
free text as plain words and is reported in ``ignored``. The operators in ``STRICT`` never do that: a value that is
missing, wrongly written or unknown returns nothing and says why. So do filters inside brackets or joined with ``OR``,
which only join words. Correspondence header operators (``from:``, ``to:``, ``subject:``, ``has:attachment``,
``privilege:``, ``type:``; correspondence.services.search) stay in the query, where that provider reads them. A filter
naming a record this proceeding does not have (or may not see) matches nothing, with the same notice for unknown and
hidden records.

Visibility: every selected record is checked the way the matching search provider checks it (proceeding-owned
work product; ``visible_events``; ``Scope.items`` for evidence items), so a filter can only remove results. Hidden
records are neither listed nor counted. A product's records (arguments, incidents, propositions, reasoning steps, gaps)
come from the source it registers in ``search.record_filters``, which applies its own visibility the same way.

Boolean words (``AND``, ``OR``, ``NOT``, brackets, phrases) are in ``search.text_operators``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db.models import Q

from . import dates, people_filter, record_filters
from .record_filters import FilterProblem, Picked
from .text_operators import BOOL_OPS, Boolean, QuerySyntaxError, boolean, only_exclusions, plain_words  # noqa: F401

OPERATOR = re.compile(r"(?<!\S)(?P<neg>-|NOT\s+)?(?P<name>[A-Za-z][A-Za-z_-]*):"
                      r"(?P<value>\"[^\"]*\"|“[^”]*”|[^\s\"“”]+)(?!\S)")
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")

STRICT = ("person", "date", "before", "after", "element", "pattern", "relation", "binder", "page")
SCOPING = ("claim", "incident", "event", "has", "review", *STRICT)
HAS_VALUES = ("gap", "shared-source")
REVIEW_VALUES = ("proposed", "reviewed")
KIND_ALIASES = {
    "allegation": "claim", "prop": "proposition", "step": "inference", "reasoning": "inference",
    "item": "evidence_item", "document": "evidence_item", "passage": "evidence_passage", "note": "draft",
    "paragraph": "pleading_paragraph", "term": "analysis_term",
}
SUPPORTED = ("kind", "case", *SCOPING)
EXAMPLES = {
    "person": 'person:"Example Company"', "date": "date:2025-03", "before": "before:2025-03-31",
    "after": "after:2025-03-01", "element": "element:causation", "pattern": "pattern:PAT-1",
    "relation": "relation:contradicts", "binder": 'binder:"Trial binder"', "page": 'binder:"Trial binder" page:143',
}
CUT = "\x00"  # where a filter was taken out of the text
UNREAD = re.compile(rf"(?<![\w-])-?({'|'.join(STRICT)}):", re.IGNORECASE)
IN_BRACKET = re.compile(rf"\(-?({'|'.join(SUPPORTED)}):", re.IGNORECASE)
WORDS_ONLY = ("AND, OR and brackets join words, not filters. Put each filter on its own, outside the brackets; "
              "filters side by side must all match.")


@dataclass
class Parsed:
    text: str
    kinds: set[str] | None = None  # from kind: operators; None when there were none
    case: str | None = None
    scopes: list[tuple[str, str]] = field(default_factory=list)
    excluded: list[tuple[str, str]] = field(default_factory=list)  # -name:value and NOT name:value
    applied: list[dict] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # wrongly written filters: nothing is searched

    @property
    def has_filters(self) -> bool:
        return bool(self.applied or self.problems)

    def values(self, name: str) -> list[str]:
        return [value for key, value in self.scopes if key == name]


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] in "\"“" and value[-1] in "\"”":
        return value[1:-1].strip()
    return value


def _accept(name: str, value: str, known_kinds: set[str]) -> str | None:
    """The normalised value if ``name:value`` is an operator this module implements, else None."""
    if name in STRICT:
        if not value:
            raise FilterProblem(f"{name}: needs a value, for example {EXAMPLES[name]}.")
        if name in ("date", "before", "after"):
            dates.check(name, value)
        return value[:200]
    if not value:
        return None
    if name == "kind":
        kind = KIND_ALIASES.get(value.lower(), value.lower())
        return kind if kind in known_kinds else None
    if name == "has":
        value = value.lower().replace("_", "-")
        return value if value in HAS_VALUES else None
    if name == "review":
        return value.lower() if value.lower() in REVIEW_VALUES else None
    if name == "event":
        value = value.removeprefix("event:")
        return value if value.isdigit() else None
    if name in ("case", "claim", "incident"):
        return value[:40]
    return None


def _provider_operator(token: str) -> bool:
    """True when a registered provider reads this ``name:value`` itself (correspondence header operators)."""
    try:
        from caseorg_core.correspondence.services.search import parse_query
    except ImportError:
        return False
    try:
        return bool(parse_query(token).used_operators)
    except Exception:  # noqa: BLE001 - a provider's parser must never break search
        return False


def parse(q: str, known_kinds: set[str]) -> Parsed:
    """Split ``q`` into free text and operators. Words inside a quoted phrase are never operators."""
    q = (q or "").replace(CUT, " ")
    quoted = [m.span() for m in QUOTED.finditer(q)]
    parsed = Parsed(text="")
    text, pos = [], 0
    for m in OPERATOR.finditer(q):
        if any(s <= m.start() < e for s, e in quoted):
            continue
        name = m.group("name").lower()
        try:
            value = _accept(name, _unquote(m.group("value")), known_kinds)
            if value is not None and m.group("neg") and name in ("kind", "case", "page"):
                raise FilterProblem(f"{name}: cannot be left out with - or NOT.")
        except FilterProblem as exc:
            parsed.problems.append(str(exc))
            value = ""
        if value is None:
            if not _provider_operator(m.group(0)):
                parsed.ignored.append(m.group(0))
            continue
        text += [q[pos:m.start()], CUT]
        pos = m.end()
        if not value:
            continue
        parsed.applied.append({"name": name, "value": value, **({"excluded": True} if m.group("neg") else {})})
        if name == "kind":
            parsed.kinds = (parsed.kinds or set()) | {value}
        elif name == "case":
            parsed.case = value
        else:
            (parsed.excluded if m.group("neg") else parsed.scopes).append((name, value))
    parsed.text = _free_text("".join([*text, q[pos:]]), parsed)
    if len(parsed.values("page")) > 1:
        parsed.problems.append("Give one page: at a time.")
    if parsed.values("page") and not any(name == "binder" for name, _ in [*parsed.scopes, *parsed.excluded]):
        parsed.problems.append(f"page: needs a binder, for example {EXAMPLES['page']}.")
    parsed.problems = list(dict.fromkeys(parsed.problems))
    return parsed


def _free_text(text: str, parsed: Parsed) -> str:
    """The words left once the filters are out; filters that were joined with words or left unread are reported."""
    bare = QUOTED.sub(lambda m: " " * len(m.group(0)), text)
    if m := UNREAD.search(bare):
        name = m.group(1).lower()
        if bare[max(0, m.start() - 1):m.start()] != "(":
            parsed.problems.append(f"{name}: could not be read. Write it without a space, and with quotes around "
                                   f"several words, for example {EXAMPLES[name]}. To search for the word itself, "
                                   f'put it in quotes: "{name}:".')
    depth = 0
    joined = bool(IN_BRACKET.search(bare) or re.search(rf"{CUT}\s*OR\b|\bOR\s*{CUT}", bare))
    for ch in bare:
        depth += (ch == "(") - (ch == ")")
        joined = joined or (ch == CUT and depth > 0)
    if joined:
        parsed.problems.append(WORDS_ONLY)
    while (shorter := re.sub(rf"{CUT}\s*AND\b|\bAND\s*{CUT}", CUT, text)) != text:
        text = shorter  # "claim:A1 AND invoice": filters and words are and-ed anyway
    return " ".join(text.replace(CUT, " ").split())


# ------------------------------------------------------------------ selection


@dataclass
class Selection:
    keys: set[str] | None  # None: no scoping filter (only kind:/case:, or only exclusions)
    notices: list[str] = field(default_factory=list)
    passages: Q | None = None  # source passages (SourceBlock) the filters allow; None when they allow none
    dropped: set[str] = field(default_factory=set)  # left out with - or NOT
    dropped_passages: Q | None = None
    notes: dict[str, str] = field(default_factory=dict)  # result key -> why a filter found it

    @property
    def narrows(self) -> bool:
        return self.keys is not None or bool(self.dropped) or self.dropped_passages is not None

    def allows(self, key: str) -> bool:
        return key not in self.dropped and (self.keys is None or key in self.keys)

    def narrow(self, blocks):
        """``blocks`` (a SourceBlock queryset) without the passages the filters rule out."""
        if self.keys is not None:
            blocks = blocks.filter(self.passages) if self.passages is not None else blocks.none()
        return blocks.exclude(self.dropped_passages) if self.dropped_passages is not None else blocks

    def load_passages(self, blocks) -> None:
        """Add the allowed passages' keys, so every search mode treats them like any other selected record."""
        if self.keys is not None and self.passages is not None:
            self.keys |= {f"block:{pk}" for pk in self.narrow(blocks).order_by().values_list("pk", flat=True)}


class Visible:
    """Lazily computed visible records of one proceeding (each set built once per search)."""

    def __init__(self, user, proceeding, sc):
        self.user, self.p, self.sc = user, proceeding, sc
        self._events = None
        self.cache: dict = {}  # for the registered record source (search.record_filters)

    @property
    def events(self) -> set[int]:
        if self._events is None:
            from caseorg_core.chronology.services import visible_events

            self._events = set(visible_events(self.p).values_list("id", flat=True))
        return self._events


def _claim_keys(v: Visible, local_id: str) -> set[str] | None:
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_core.chronology.models import ClaimEvent

    claim = ClaimIssue.objects.filter(proceeding=v.p, local_id__iexact=local_id).first()
    if claim is None:
        return None
    keys = {f"claim:{claim.id}"}
    keys |= {f"para:{pid}" for pid in claim.paragraph_links.values_list("paragraph_id", flat=True)}
    keys |= {f"event:{eid}" for eid in ClaimEvent.objects.filter(claim=claim).values_list("event_id", flat=True)
             if eid in v.events}
    return keys | record_filters.source().claim_keys(v, claim)


def _event_keys(v: Visible, value: str) -> set[str] | None:
    return {f"event:{value}"} if int(value) in v.events else None


NAMES = {"claim": "allegation", "person": "person or organisation"}


def _picked(found) -> Picked | None:
    return Picked(keys=found) if isinstance(found, set) else found


def _pick(v: Visible, parsed: Parsed, name: str, value: str) -> Picked | None:
    """What one filter selects, or None when this proceeding has no such record."""
    source = record_filters.source()
    if name == "claim":
        return _picked(_claim_keys(v, value))
    if name == "incident":
        return _picked(source.incident_keys(v, value))
    if name == "event":
        return _picked(_event_keys(v, value))
    if name == "review":
        return _picked(source.review_keys(v, value))
    if name == "person":
        return people_filter.pick(v, value)
    if name == "has" and value == "gap" and not parsed.values("element"):
        return _picked(source.gap_keys(v))
    if name == "has":
        name = value
    # A claim or element in the same query says whose links, gaps or elements are meant.
    out = None
    page = (parsed.values("page") or [""])[0]
    for claim in _claims(v, parsed) or [None]:
        for element in (parsed.values("element") if name in ("relation", "gap") else []) or [""]:
            found = source.operator_keys(v, name, value, claim=claim, element=element, page=page)
            if found is None:
                return None
            out = found if out is None else out & found
    return out


def _claims(v: Visible, parsed: Parsed) -> list:
    from caseorg_core.cases.models import ClaimIssue

    if "claims" not in v.cache:
        found = [ClaimIssue.objects.filter(proceeding=v.p, local_id__iexact=c).first() for c in parsed.values("claim")]
        v.cache["claims"] = [c for c in found if c is not None]
    return v.cache["claims"]


def _missing(name: str, value: str) -> str:
    return f"No {NAMES.get(name, name)} {value} in this case."


def select(user, proceeding, sc, parsed: Parsed) -> Selection:
    """The visible result keys the filters allow, what they leave out, and a notice for each that found nothing."""
    sel = Selection(keys=None)
    if parsed.problems:
        sel.keys = set()
        sel.notices += parsed.problems
        return sel
    if parsed.case is not None and parsed.case.casefold() != proceeding.code.casefold():
        sel.keys = set()
        sel.notices.append(f"case:{parsed.case} names another case; this search covers {proceeding.code} only.")
        return sel
    v = Visible(user, proceeding, sc)
    picks: list[Picked] = []

    def run(name, value, pick):
        try:
            found = pick()
        except FilterProblem as exc:
            sel.notices.append(str(exc))
            return None
        if found is None:
            sel.notices.append(_missing(name, value))
        elif found.notice:
            sel.notices.append(found.notice)
        return found

    for name, value in parsed.scopes:
        if name in (*dates.NAMES, "page"):
            continue
        found = run(name, value, lambda n=name, x=value: _pick(v, parsed, n, x))
        if name in ("claim", "element") and found is not None and parsed.values("relation"):
            continue  # relation: already looked inside it
        picks.append(found or Picked(keys=set()))
    # date:, before: and after: describe one period together.
    if any(name in dates.NAMES for name, _ in parsed.scopes):
        picks.append(run("date", "", lambda: dates.pick(v, parsed.scopes)) or Picked(keys=set()))
    for found in picks:
        sel.notes.update({k: "; ".join(filter(None, (sel.notes.get(k), note))) for k, note in found.notes.items()})
        if sel.keys is None:
            sel.keys, sel.passages = set(found.keys), found.passages
        else:
            both = Picked(sel.keys, sel.passages) & found
            sel.keys, sel.passages = both.keys, both.passages
    for name, value in parsed.excluded:
        if name in dates.NAMES:
            found = run(name, value, lambda n=name, x=value: dates.pick(v, [*_dimension(parsed), (n, x)]))
        else:
            found = run(name, value, lambda n=name, x=value: _pick(v, parsed, n, x))
        if found is None:  # a mistyped exclusion must not show what it was meant to hide
            sel.keys, sel.passages = set(), None
            continue
        sel.dropped |= found.keys
        if found.passages is not None:
            sel.dropped_passages = found.passages if sel.dropped_passages is None else (
                sel.dropped_passages | found.passages)
    if sel.keys is not None:
        sel.keys -= sel.dropped
    sel.notices = list(dict.fromkeys(sel.notices))
    return sel


def _dimension(parsed: Parsed) -> list[tuple[str, str]]:
    return [(n, x) for n, x in parsed.scopes if n == "date" and x.lower() in dates.DIMENSIONS]


# ------------------------------------------------------------------ listing (filters without free text)


def listing(user, proceeding, sc, keys: set[str], wanted: set[str]) -> list[dict]:
    """Result rows for ``keys`` in the shapes search.service and the providers use, in a stable order."""
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_core.chronology.models import Event

    from . import service

    by_kind: dict[str, list[int]] = {}
    for key in keys:
        kind, _, raw = key.partition(":")
        by_kind.setdefault(kind, []).append(int(raw))
    code = proceeding.code
    match = ["filter"]
    out: list[dict] = []

    def ids(kind):
        return sorted(by_kind.get(kind, []))

    def product_rows(kind):
        return record_filters.source().rows(kind, proceeding, ids(kind)) if kind in wanted else []

    if "claim" in wanted:
        claims = ClaimIssue.objects.filter(proceeding=proceeding, id__in=ids("claim")).prefetch_related(
            service._paragraph_prefetch()).order_by("order", "id")
        out += [service.claim_result(proceeding, c, match) for c in claims]
    if "pleading_paragraph" in wanted:
        for para in service._paragraphs(proceeding).filter(id__in=ids("para")):
            out.append(service.paragraph_result(proceeding, para, match,
                                                service.excerpt_around(para.text, [])))
    if "person" in wanted:
        out += people_filter.rows(proceeding, ids("person"))
    out += product_rows("argument")
    if "event" in wanted:
        for e in Event.objects.filter(id__in=ids("event"), links__proceeding=proceeding).distinct().order_by(
                "date_start", "id"):
            out.append({"kind": "event", "key": f"event:{e.id}", "id": e.id,
                        "title": f"{e.date_label} · {e.description[:120]}", "excerpt": e.description[:240],
                        "url": f"/c/{code}/chronology?event={e.id}"})
    for kind in ("incident", "proposition", "inference"):
        out += product_rows(kind)
    mail_items: set[int] = set()
    if "correspondence" in wanted and by_kind.get("correspondence"):
        rows, mail_items = people_filter.mail_rows(proceeding, ids("correspondence"))
        out += rows
    if "binder_location" in wanted and by_kind.get("leaf"):
        out += record_filters.source().rows("binder_location", proceeding, ids("leaf"))
    if "evidence_item" in wanted:
        for item_id in ids("item"):
            item = sc.items.get(item_id) if item_id not in mail_items else None  # listed once, as the message
            if item is not None:
                out.append(service.item_result(sc, item, match))
    for row in out:
        row.setdefault("match", match)
        row.setdefault("highlights", [])
        row.setdefault("label", "")
        row.setdefault("snippet", row.get("excerpt", ""))
    return out


def result_key(row: dict) -> str:
    """The key a result row stands for; an analysis_term hit stands for its target record."""
    if row.get("kind") == "analysis_term" and row.get("target_kind"):
        prefix = {"prop": "proposition"}.get(row["target_kind"], row["target_kind"])
        return f"{prefix}:{row.get('target_id')}"
    return row["key"]
