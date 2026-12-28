"""Print & share, step 3: what an export would hold and leave out, before it is made.

``check`` takes the body of ``POST exports``, cleans it the same way and runs the same build (``snapshots.run``), so
its numbers are those of the export made from it now. It stores nothing. The worker still decides again when it
freezes the export. For the app only: none of this ever goes into a file.

A record is counted and named as left out only when this case may open it and may see a reason (``snapshots``).
"""

from __future__ import annotations

from urllib.parse import quote

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.chronology.models import Event, EventRelation
from caseorg_core.citations import review_state
from caseorg_core.citations.models import Anchor
from caseorg_legal.applications import pinpoints
from caseorg_legal.applications.models import OrderTerm

from ..models import FactualProposition, InferenceChallenge, InferenceStep, PropositionPosition, ReliefBasis, RulingLink
from . import export_jobs, reports, snapshots
from .common import AnalysisError

ROW_LIMIT = 200  # rows named; the counts are always whole


def check(proceeding: Proceeding, user, raw) -> dict:
    if isinstance(raw, dict) and reports.is_report(raw.get("kind")):
        raise AnalysisError("A report has its own preview.")
    request, _edition = export_jobs.clean_request(proceeding, user, raw)
    data, ctx = snapshots.run(proceeding, user, request)
    left_out = ctx.omitted
    cited = ctx.cited
    anchors = Anchor.objects.select_related("version").filter(id__in=list(cited))
    again = review_state.read_again(proceeding, anchors)
    return {
        "included": _included(data),
        "left_out": ctx.omitted_count,
        "left_out_rows": _named(proceeding, left_out),
        "no_paper_place": [_passage(pk, s) for pk, s in cited.items() if s["paper_missing"]],
        "to_check": [_passage(pk, s) for pk, s in cited.items() if pk in again],
    }


def _included(data: dict) -> dict:
    """How many of the kind's own records the export holds, each once, and how many passages they cite."""
    kind = data["kind"]
    if kind in ("chronology", "key_events"):
        unit, count = "event", len(data[kind]["rows"])
    elif kind == "matrix":
        unit, count = "proposition", len({
            p["local_id"] for c in data["matrix"]["claims"] for e in c["elements"] for p in e["propositions"]})
    elif kind == "relationship":
        unit, count = "event", len({
            n["id"] for d in data["relationship"]["diagrams"] for n in d["nodes"] if n["kind"] == "event"})
    elif kind == "proof":
        unit, count = "step", len(data["proof"]["steps"])
    else:
        unit, count = "argument", len(data["worksheet"]["arguments"])
    return {"unit": unit, "count": count, "sources": len(data["sources"])}


def _passage(anchor_id: int, source: dict) -> dict:
    start, end = source["page_start"], source["page_end"]
    pages = "" if start is None else f"pp. {start}–{end}" if end and end != start else f"p. {start}"
    return {"anchor": anchor_id, "label": source["evidence_label"], "title": source["title"],
            "version": source["version"], "page": start, "where": source.get("locator_label") or pages}


# ------------------------------------------------------------------ names of the records left out


def _named(proceeding: Proceeding, left_out: dict[str, list[int]]) -> list[dict]:
    """One query for each kind of record, however many there are."""
    rows: list[dict] = []
    for kind, name in NAMES.items():
        rows += name(proceeding, left_out.get(kind, [])) if left_out.get(kind) else []
    return rows[:ROW_LIMIT]


def _row(what: str, title: str, url: str, label: str = "") -> dict:
    return {"what": what, "label": label, "title": snapshots._clip(title, 300), "url": url}


def _event_url(proceeding: Proceeding, event_id: int) -> str:
    return f"/c/{proceeding.code}/chronology?event={event_id}"


def _fact_url(proceeding: Proceeding, local_id: str) -> str:
    return f"/c/{proceeding.code}/analysis/matrix?proposition={quote(local_id, safe='')}"


def _step_url(proceeding: Proceeding, local_id: str) -> str:
    return f"/c/{proceeding.code}/analysis/proof?inference={quote(local_id, safe='')}"


def _events(p, ids):
    return [_row("Event", e.description, _event_url(p, e.id), e.date_label or "Date unknown")
            for e in Event.objects.filter(id__in=ids).order_by("date_start", "id")]


def _relations(p, ids):
    return [_row("Link between events",
                 f"{snapshots._clip(r.from_event.description, 120)} — {r.get_kind_display().lower()} — "
                 f"{snapshots._clip(r.to_event.description, 120)}", _event_url(p, r.from_event_id))
            for r in EventRelation.objects.filter(id__in=ids).select_related("from_event", "to_event").order_by("id")]


def _facts(p, ids):
    found = FactualProposition.objects.filter(id__in=ids)
    return [_row("Proposition", f.text, _fact_url(p, f.local_id), f.local_id)
            for f in sorted(found, key=lambda f: snapshots._natural(f.local_id))]


def _positions(p, ids):
    found = list(PropositionPosition.objects.filter(id__in=ids)
                 .select_related("proposition", "party__party").order_by("proposition_id", "id"))
    show_kept((found, "party"))
    return [_row("Position", f"{pos.party.party.display_name}: {pos.get_stance_display().lower()}",
                 _fact_url(p, pos.proposition.local_id), pos.proposition.local_id)
            for pos in found]


def _steps(p, ids):
    found = InferenceStep.objects.filter(id__in=ids).select_related(
        "conclusion_proposition", "conclusion_element__claim", "conclusion_claim")
    return [_row("Reasoning step", snapshots._conclusion_text(s), _step_url(p, s.local_id), s.local_id)
            for s in sorted(found, key=lambda s: snapshots._natural(s.local_id))]


def _challenges(p, ids):
    return [_row("Challenge", f"{c.get_kind_display()}: {c.reasoning}", _step_url(p, c.target.local_id),
                 c.target.local_id)
            for c in InferenceChallenge.objects.filter(id__in=ids).select_related("target").order_by("target_id", "id")]


def _relief_bases(p, ids):
    return [_row("Basis for relief", b.relief.wording,
                 f"/c/{p.code}/case/relief?relief={quote(b.relief.local_id, safe='')}", b.relief.local_id)
            for b in ReliefBasis.objects.filter(id__in=ids).select_related("relief").order_by("relief_id", "id")]


def _terms(p, ids):
    return [_row("Ruling", t.exact_text, pinpoints.term_url(p.code, t))
            for t in OrderTerm.objects.filter(id__in=ids).select_related("determination").order_by("id")]


def _ruling_links(p, ids):
    return [_row("Link to a ruling", link.term.exact_text, pinpoints.term_url(p.code, link.term))
            for link in RulingLink.objects.filter(id__in=ids).select_related("term__determination").order_by("id")]


NAMES = {
    "event": _events, "event_relation": _relations, "proposition": _facts, "position": _positions,
    "inference_step": _steps, "inference_challenge": _challenges, "relief_basis": _relief_bases,
    "order_term": _terms, "ruling_link": _ruling_links,
}
