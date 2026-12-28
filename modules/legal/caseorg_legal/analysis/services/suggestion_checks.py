"""What might be wrong with a waiting suggestion: the checks that need this case's facts, chronology and case law.

``caseorg_core.ai.services.suggestion_checks`` has the checks that need only the file and the people. This adds the
others and answers for every kind of row in Inbox → AI suggestions, in a fixed number of queries. Fixed sentences, no
AI, nothing stored. Each one reads a record, so it is right or wrong by construction. Those that compare the words of an
evidence link with its fact are in ``suggestion_link_checks`` and are measured.

Uses come from ``scoped_uses``, events from this case and passages from the core checks, which read them again through
the scope and policy layer. A suggestion with a source that is hidden here gets no answer, and no hidden source, event
or case is ever named or counted.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import proposals as ai_proposals
from caseorg_core.ai.services import snippets as ai_snippets
from caseorg_core.ai.services import suggestion_checks as core
from caseorg_core.ai.services.suggestion_checks import NOTE, WARNING, Findings, Result, Subject, Wording, found, nothing
from caseorg_core.chronology.models import Precision
from caseorg_core.chronology.services import visible_events
from caseorg_legal.arguments.services import scoped_uses
from caseorg_legal.research.models import AuthorityProposal

from ..models import GraphSuggestion, LinkBasis
from . import suggestion_link_checks as link_checks
from . import suggestions as analysis
from .origins import visible_origin_keys

DATE_WORKED_OUT = Wording("date_worked_out", 10, WARNING, "Date was worked out.",
                          "The document does not state this date. How it was counted: {worked_out}")
NOT_DONE = Wording("not_done", 15, WARNING, "May not have happened.",
                   "These words are read as {stance}, not as something that happened.")
ALREADY_THERE = Wording("already_there", 17, WARNING, "Same day.",
                        "The chronology already has an event on {date}: “{title}”. Check that this is not the same one.")
SAME_ORIGIN = Wording("same_origin", 22, NOTE, "Not a second source.",
                      "This has the same original as {label}, already linked to this fact.")
NO_DIRECTION = Wording("no_direction", 24, NOTE, "Not for or against yet.",
                       "This would be linked as context only. If the words support or contradict the fact, choose that "
                       "under Edit first.")
PINPOINTS = Wording("pinpoints", 28, NOTE, "Paragraph numbers not checked.",
                    "AI gave these. Look them up in the decision.")
ONLY_SOURCE = Wording("only_source", 29, NOTE, "Only source.", "No other source is linked to this fact here.")

LEDGER_ROW = "selected-claim-ledger-credit"
STANCES = {"denied": "denied", "hypothetical": "only possible", "alleged": "alleged"}
OPEN = (GraphSuggestion.Status.PROPOSED, GraphSuggestion.Status.NEEDS_SOURCES, GraphSuggestion.Status.UNRESOLVED)

Extra = dict[str, list[Result]]


# ------------------------------------------------------------------ each source


def _proposals(proceeding, items: list[dict], extra: Extra) -> list[Subject]:
    subjects, links = [], {}
    for item in items:
        linked = item["kind"] == Proposal.Kind.EVIDENCE_USE and bool(item["payload"].get("link_basis"))
        subject = core.from_proposal(item, words_from_file=linked)
        if subject is None:
            continue
        if item["kind"] == Proposal.Kind.DEADLINE:
            worked_out = str(item["payload"].get("worked_out") or "").strip()
            if worked_out:
                extra[subject.key].append(found(DATE_WORKED_OUT, worked_out=worked_out))
            else:
                extra[subject.key].append(nothing(DATE_WORKED_OUT))
                subject = replace(subject, day=str(item["payload"].get("date") or ""))
        elif item["kind"] == Proposal.Kind.ARGUMENT:
            subject = replace(subject, wants_source=True)
        elif linked:
            links[item["id"]] = item["payload"].get("role")
        subjects.append(subject)
    if links:
        _links(proceeding, links, extra)
    return subjects


def _links(proceeding, roles: dict[int, str], extra: Extra) -> None:
    """What is already linked to the same facts: another copy of this source, or nothing yet."""
    bases = list(LinkBasis.objects.filter(proceeding=proceeding, proposal_id__in=roles)
                 .select_related("anchor__version__evidence_item", "proposition"))
    written_by = link_checks.writers(b.anchor for b in bases)
    uses = defaultdict(dict)  # fact -> item -> label
    rows, parents = set(), {}

    def note(item, blob_id):
        rows.add((item.pk, blob_id, None))
        parents[item.pk] = item.copied_from_id

    for use in scoped_uses(proceeding, proposition_id__in={b.proposition_id for b in bases}).select_related(
            "evidence_item", "acquisition"):
        uses[use.proposition_id][use.evidence_item_id] = use.evidence_item.label
        note(use.evidence_item, use.acquisition.blob_id)
    for basis in bases:
        note(basis.anchor.version.evidence_item, basis.anchor.version.blob_id)
    origins = visible_origin_keys(proceeding.pk, rows, parents=parents)
    for basis in bases:
        results = extra[f"proposal:{basis.proposal_id}"]
        mine = basis.anchor.version.evidence_item_id
        others = {item: label for item, label in uses[basis.proposition_id].items() if item != mine}
        same = sorted(label for item, label in others.items() if origins[item] == origins[mine])
        results.append(found(SAME_ORIGIN, label=same[0]) if same else nothing(SAME_ORIGIN))
        results.append(nothing(ONLY_SOURCE) if others else found(ONLY_SOURCE))
        context = roles[basis.proposal_id] == "context"
        results.append(found(NO_DIRECTION) if context else nothing(NO_DIRECTION))
        if not basis.rule.startswith(LEDGER_ROW):  # a row of a table is no statement
            results += link_checks.checks(basis.proposition.text, basis.anchor.quote, written_by.get(basis.anchor_id, ""))


def _analysis(user, proceeding, rows: list[dict], extra: Extra) -> tuple[list[Subject], dict[str, tuple[str, str]]]:
    """``rows``: the list's own ``local_id`` and ``title`` of each waiting suggestion. Also the day and description of
    each one that would add an event on a day."""
    titles = {row["local_id"]: row["title"] for row in rows}
    if not titles:
        return [], {}
    ctx = analysis.ReadContext(proceeding, user)
    subjects, events = [], {}
    for s in GraphSuggestion.objects.filter(proceeding=proceeding, local_id__in=titles, status__in=OPEN).prefetch_related(
            "citations__anchor__version__evidence_item"):
        cited = [c for c in s.citations.all() if c.resolved]
        if analysis._unavailable_title(s, ctx) or not all(ctx.citation_visible(c) for c in cited):
            continue
        key = f"analysis:{s.local_id}"
        fact = analysis.fact_payload(s, ctx)
        if (s.payload or {}).get("fact") and fact is None:
            continue
        if fact:
            stance = STANCES.get(fact["stance"])
            extra[key].append(found(NOT_DONE, stance=stance) if stance else nothing(NOT_DONE))
        day, wants_day = _event_day(s)
        if day:
            events[key] = (day, str(s.payload.get("description") or ""))
        subjects.append(Subject(
            key=key, title=titles[s.local_id], day=day, wants_day=wants_day, words_from_file=True,
            citations=tuple({"anchor_id": c.anchor_id, "label": c.anchor.version.evidence_item.label,
                             "version": c.anchor.version.number, "quote": c.anchor.quote} for c in cited),
        ))
    return subjects, events


def _event_day(s: GraphSuggestion) -> tuple[str, bool]:
    """The day an event would be saved with, and whether it will have none. A date with two readings has its own
    question in the panel, and a month or a year is not a day."""
    if s.kind != GraphSuggestion.Kind.EVENT or analysis._date_choices(s):
        return "", False
    when = (s.payload or {}).get("date") or {}
    start = str(when.get("date_start") or "")
    if not start:
        return "", True
    return (start, False) if when.get("precision") == Precision.DAY and not when.get("date_end") else ("", False)


def _already_there(proceeding, days: dict[str, tuple[str, str]], extra: Extra) -> None:
    """``days``: suggestion -> (day, title). The event with the same title first, else the oldest."""
    if not days:
        return
    events = defaultdict(list)
    for day, title in visible_events(proceeding).filter(
            precision=Precision.DAY, archived_at__isnull=True, date_start__in={day for day, _ in days.values()},
    ).order_by("pk").values_list("date_start", "description").distinct():
        events[day.isoformat()].append(title)
    for key, (day, title) in days.items():
        there = events.get(day)
        if there:
            same = next((t for t in there if t.strip().casefold() == title.strip().casefold()), there[0])
            extra[key].append(found(ALREADY_THERE, date=core.plain_day(day), title=same.rstrip(" .")))
        else:
            extra[key].append(nothing(ALREADY_THERE))


def _law(proceeding, ids: list[int], extra: Extra) -> list[Subject]:
    if not ids:
        return []
    subjects = []
    for pk, pinpoints in AuthorityProposal.objects.filter(
            proceeding=proceeding, pk__in=ids, status=AuthorityProposal.Status.PENDING,
    ).values_list("pk", "suggested_pinpoints"):
        key = f"law:{pk}"
        extra[key].append(found(PINPOINTS) if pinpoints else nothing(PINPOINTS))
        subjects.append(Subject(key=key))
    return subjects


# ------------------------------------------------------------------ answers


def _answer(user, proceeding, *, proposals=(), snippets=(), analysed=(), law=()) -> dict[str, Findings]:
    extra: Extra = defaultdict(list)
    subjects = _proposals(proceeding, list(proposals), extra)
    descriptions = {f"proposal:{i['id']}": str(i["payload"].get("description") or "")
                    for i in proposals if i["kind"] == Proposal.Kind.EVENT}
    days = {s.key: (s.day, descriptions[s.key]) for s in subjects if s.key in descriptions and s.day}
    from_analysis, more_days = _analysis(user, proceeding, list(analysed), extra)
    _already_there(proceeding, days | more_days, extra)
    subjects += from_analysis
    subjects += [s for s in map(core.from_snippet, snippets) if s is not None]
    law_subjects = _law(proceeding, list(law), extra)
    results = core.run(user, proceeding, subjects)
    # A decision named by an AI has no words of a file to compare, so the core checks have nothing to say about it.
    results |= {s.key: [] for s in law_subjects}
    return {key: core.settle([*found_here, *extra.get(key, ())]) for key, found_here in results.items()}


def for_rows(user, proceeding, rows: Iterable[dict]) -> dict[str, Findings]:
    """For rows of the Inbox list that wait for a decision."""
    of = defaultdict(list)
    for row in rows:
        of[row["source"]].append(row)
    return _answer(
        user, proceeding, proposals=[r["item"] for r in of["proposal"]], snippets=[r["item"] for r in of["snippet"]],
        analysed=[{"local_id": r["ref"], "title": r["title"]} for r in of["analysis"]], law=[r["id"] for r in of["law"]],
    )


def for_keys(user, proceeding, keys: Iterable[str]) -> dict[str, Findings]:
    """For suggestions named by key, read again now. One that is unknown, decided or hidden here is left out."""
    of = defaultdict(set)
    for key in keys:
        source, _, ident = key.partition(":")
        if source == "analysis":
            of[source].add(ident)
        elif ident.isascii() and ident.isdigit() and len(ident) < 19:
            of[source].add(int(ident))
    given = {}
    if of["proposal"]:
        given["proposals"] = ai_proposals.list_proposals(
            user, proceeding, status=Proposal.Status.PENDING, limit=None, proposal_ids=of["proposal"])
    if of["snippet"]:
        given["snippets"] = ai_snippets.list_snippets(user, proceeding, snippet_ids=of["snippet"])
    if of["analysis"]:
        ctx = analysis.ReadContext(proceeding, user)
        waiting = analysis.visible_queue(proceeding, user).filter(local_id__in=of["analysis"], status__in=OPEN)
        given["analysed"] = [analysis.summary_payload(s, ctx) for s in waiting]
    return _answer(user, proceeding, **given, law=of["law"])


def add_to(user, proceeding, rows: list[dict]) -> None:
    """Give each waiting row its counts, codes, whether anything was compared, and its first warning. A row without an
    answer gets nothing."""
    waiting = [row for row in rows if row["status"] == "suggested"]
    if not waiting:
        return
    answers = for_rows(user, proceeding, waiting)
    for row in waiting:
        if row["key"] in answers:
            row["checks"] = summary(answers[row["key"]])


def summary(findings: Findings) -> dict:
    warnings = [c for c in findings.found if c.level == WARNING]
    out = {"warnings": len(warnings), "notes": len(findings.found) - len(warnings), "codes": codes(findings),
           # The list may only say "nothing to point out" when the date it would save, or the numbers of a translation, were too.
           "ran": bool(findings.compared) and not {"dates", "numbers"} & set(findings.skipped)}
    if warnings:
        out["first"] = {"short": warnings[0].short, "text": warnings[0].text}
    return out


def codes(findings: Findings) -> list[str]:
    return list(dict.fromkeys(c.code for c in findings.found))


def payload(key: str, findings: Findings) -> dict:
    return {"key": key, "compared": list(findings.compared), "skipped": list(findings.skipped),
            "found": [{"code": c.code, "level": c.level, "short": c.short, "text": c.text} for c in findings.found]}
