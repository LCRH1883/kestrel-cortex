"""How much of a pleading has been answered: the one rule behind the Paragraphs page and the response worksheet.

Counted for each answering party on its own, over the main numbered paragraphs that state facts (Part 1). A paragraph
is answered when the party expressly admitted it, denied it, admitted it in part or said it is outside its knowledge,
or when every one of its sub-paragraphs is answered. An answer nobody has checked, a position a rule presumes and a
response nobody found are not answers. They are reported beside the count, never in it.

"No answer" here means none is recorded in this app. It does not mean the party gave none.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import Q, QuerySet

from caseorg_core.cases.roles import kept_roles

from .models import DocumentClass, ParagraphAnchor, ResponseMatch
from .visibility import visible_family_versions

ANSWERED, TO_CHECK, BY_RULE, NONE, RELIEF = "answered", "to_check", "by_rule", "none", "relief"
Stance, Basis = ResponseMatch.Stance, ResponseMatch.BasisKind
FACT_STANCES = (Stance.ADMITS, Stance.DENIES, Stance.PARTLY, Stance.NO_KNOWLEDGE)

PART_ONE = re.compile(r"^part\s+1\b", re.IGNORECASE)
# A petition or an application asks for its orders in Part 1 and states its facts in Part 2.
ORDERS_SOUGHT = re.compile(r"\b(orders?|relief)\b.*\bsought\b", re.IGNORECASE)
FACTUAL_BASIS = re.compile(r"^part\s+\d+\b.*\bfactual\s+basis\b", re.IGNORECASE)


def visible_matches(proceeding) -> QuerySet[ResponseMatch]:
    """Answers this case may see: one read from a response the case may not open is left out."""
    return ResponseMatch.objects.filter(
        Q(responding_paragraph__isnull=True)
        | Q(responding_paragraph__family_version__in=visible_family_versions(proceeding))
    )


def counts_as(match: ResponseMatch) -> str:
    """What one recorded answer is worth in the count."""
    if match.basis_kind == Basis.UNREVIEWED:
        return TO_CHECK
    if match.basis_kind == Basis.DEEMED_RULE:
        return BY_RULE
    if match.basis_kind != Basis.EXPRESS:
        return NONE
    return ANSWERED if match.stance in FACT_STANCES else RELIEF


def states_facts(part: str) -> bool:
    part = (part or "").strip()
    return bool(FACTUAL_BASIS.match(part) or (PART_ONE.match(part) and not ORDERS_SOUGHT.search(part)))


@dataclass
class _Node:
    """A paragraph with the sub-paragraphs under it."""

    para: ParagraphAnchor
    subs: list[_Node] = field(default_factory=list)

    def walk(self) -> Iterable[_Node]:
        yield self
        for sub in self.subs:
            yield from sub.walk()


def _main_paragraphs(paras: Iterable[ParagraphAnchor]) -> list[_Node]:
    """Main paragraphs, each with its sub-paragraphs. Paragraphs come in the order of the document."""
    mains: list[_Node] = []
    path: list[_Node] = []
    for para in paras:
        if para.kind != ParagraphAnchor.Kind.PARAGRAPH or para.left_out or not para.effective_text.strip():
            continue  # a left-out row needs no answer
        if path and path[0].para.part != para.part:
            path = []
        path = [node for node in path if node.para.level < para.level]
        node = _Node(para)
        if path:
            path[-1].subs.append(node)
        elif para.level == 0:
            mains.append(node)
        else:
            continue  # a sub-paragraph with no paragraph above it is not counted
        path.append(node)
    return mains


@dataclass
class Progress:
    """``unit`` is "facts", or "paragraphs" when the pleading has no part that states facts."""

    unit: str
    counted: list[int]
    # {main paragraph: {party: (state, stances)}}, for every party asked about.
    states: dict[int, dict[int, tuple[str, list[str]]]]

    def of(self, party_id: int) -> dict:
        rows = [by_party[party_id] for by_party in self.states.values()]
        states = [state for state, _ in rows]
        return {
            ANSWERED: states.count(ANSWERED),
            TO_CHECK: states.count(TO_CHECK),
            BY_RULE: states.count(BY_RULE),
            NONE: states.count(NONE),
            # Paragraphs with this answer. One whose sub-paragraphs are answered differently is under each answer.
            "by_stance": {str(s): sum(1 for _, stances in rows if s in stances) for s in FACT_STANCES},
        }

    def answered_by_all(self, party_ids: Iterable[int]) -> int:
        ids = list(party_ids)
        return sum(1 for by_party in self.states.values() if ids and all(by_party[p][0] == ANSWERED for p in ids))


def _state(node: _Node, given: dict[int, ResponseMatch]) -> tuple[str, list[str]]:
    def answered(n: _Node) -> bool:
        match = given.get(n.para.id)
        if match is not None and counts_as(match) == ANSWERED:
            return True
        return bool(n.subs) and all(answered(sub) for sub in n.subs)

    matches = [given[n.para.id] for n in node.walk() if n.para.id in given]
    kinds = {counts_as(m) for m in matches}
    if answered(node):
        said = {m.stance for m in matches if counts_as(m) == ANSWERED}
        return ANSWERED, [str(s) for s in FACT_STANCES if s in said]
    return next((kind for kind in (TO_CHECK, BY_RULE) if kind in kinds), NONE), []


def measure(paras: Iterable[ParagraphAnchor], matches: Iterable[ResponseMatch], party_ids: Iterable[int]) -> Progress:
    """Where each party stands on each counted paragraph. ``matches`` must already be ones the reader may see."""
    mains = _main_paragraphs(paras)
    facts = [n for n in mains if states_facts(n.para.part)]
    counted = facts or mains
    given: dict[int, dict[int, ResponseMatch]] = {party_id: {} for party_id in party_ids}
    for match in matches:
        if match.responding_party_id in given:
            given[match.responding_party_id][match.source_paragraph_id] = match
    return Progress(
        unit="facts" if facts else "paragraphs",
        counted=[n.para.id for n in counted],
        states={n.para.id: {party_id: _state(n, own) for party_id, own in given.items()} for n in counted},
    )


def _payload(progress: Progress, matches: Iterable[ResponseMatch], kept: dict) -> dict | None:
    """The count for each party with a recorded answer; None when there is none, so that no count is shown.
    ``kept`` (``cases.roles.kept_roles``): an answer recorded for a merged person's own role has the kept one's name."""
    given = {m.responding_party_id: m.responding_party for m in matches}
    names = {pk: kept.get(pk, role).party.display_name for pk, role in given.items()}
    if not names:
        return None
    parties = sorted(names.items(), key=lambda item: (item[1].casefold(), item[0]))
    return {
        "unit": progress.unit,
        "total": len(progress.counted),
        "parties": [{"party_id": pid, "name": name, **progress.of(pid)} for pid, name in parties],
    }


def add_to_register(proceeding, rows: list[dict]) -> None:
    """Give each pleading in the Documents list its count, for its current version: two queries, however many rows."""
    wanted = {
        row["current_version"]["id"]: row for row in rows
        if row["current_version"] and (row["doc_type"]["is_pleading"] or row["home_class"] == DocumentClass.PLEADINGS)
    }
    for row in rows:
        row["answers"] = None
    if not wanted:
        return
    matches: dict[int, list[ResponseMatch]] = defaultdict(list)
    for match in visible_matches(proceeding).filter(
        source_paragraph__family_version__in=visible_family_versions(proceeding).filter(id__in=wanted)
    ).select_related("source_paragraph", "responding_party__party"):
        matches[match.source_paragraph.family_version_id].append(match)
    paras: dict[int, list[ParagraphAnchor]] = defaultdict(list)
    for para in ParagraphAnchor.objects.filter(family_version_id__in=matches).only(
        "family_version_id", "part", "kind", "level", "order", "left_out", "text", "corrected_text", "marks"
    ).order_by("order", "id"):
        paras[para.family_version_id].append(para)
    kept = kept_roles(m.responding_party for given in matches.values() for m in given)
    for version_id, given in matches.items():
        progress = measure(paras[version_id], given, {m.responding_party_id for m in given})
        wanted[version_id]["answers"] = _payload(progress, given, kept)


def annotate(paras: Iterable[ParagraphAnchor], rows: list[dict]) -> dict | None:
    """Mark the Paragraphs page's rows with what counts, and return the count for each party with a recorded answer.

    Reads only what the page has already loaded: the same paragraphs, and the answers this case may see.
    """
    paras = list(paras)
    matches = [m for p in paras for m in p.response_matches.all()]
    progress = measure(paras, matches, {m.responding_party_id for m in matches})
    worth = {m.id: counts_as(m) for m in matches}
    for row in rows:
        states = progress.states.get(row["id"], {})
        row["counted"] = row["id"] in progress.states
        row["standing"] = [{"party_id": pid, "state": s, "stances": said} for pid, (s, said) in states.items()]
        for response in row["responses"]:
            response["counts_as"] = worth[response["id"]]
    return _payload(progress, matches, kept_roles(m.responding_party for m in matches))
