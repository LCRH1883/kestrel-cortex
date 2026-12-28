"""Relief and court rulings in the proof map's exports: the rows an Argdown file or frozen snapshot carries, and the
check that a frozen one may still be served. The PDF and HTML tables are in ``export_court``."""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_legal.applications import pinpoints
from caseorg_legal.relief.models import ReliefClaim, ReliefSought

from ..models import ReviewStatus
from .court import (
    RELIEF_STATUS_WORDS, RULING_WORDS, _target_label, _visible_links, amount_text, basis_payload, context_text,
    link_payload, visible_bases, where_text,
)



def export_rows(proceeding: Proceeding, built: dict | None) -> tuple[list[dict], list[dict]]:
    """``(relief, rulings)`` with the rows they came from. ``built`` is the map being exported: only what it shows is
    listed, with only the links it draws. ``None`` is the whole case."""
    shown = None if built is None else {n["id"] for n in built["nodes"]}
    drawn = None if built is None else {e["id"] for e in built["edges"]}

    def keep(edge: str) -> bool:
        return drawn is None or edge in drawn

    claims: dict[int, list] = {}
    for link in (ReliefClaim.objects.filter(relief__proceeding=proceeding, claim__proceeding=proceeding)
                 .select_related("claim").order_by("claim__order", "claim_id")):
        if keep(f"reliefclaim:{link.id}"):
            claims.setdefault(link.relief_id, []).append(_target_label("claim", link.claim))
    bases: dict[int, list] = {}
    for b in visible_bases(proceeding):
        if keep(f"reliefbasis:{b.id}"):
            bases.setdefault(b.relief_id, []).append({"row": b, **basis_payload(b)})
    relief = [
        {"row": r, "claims": claims.get(r.id, []), "bases": bases.get(r.id, [])}
        for r in ReliefSought.objects.filter(proceeding=proceeding)
        if shown is None or f"relief:{r.id}" in shown
    ]
    links: dict[int, list] = {}
    for link in _visible_links(proceeding):
        if keep(f"ruling:{link.id}"):
            links.setdefault(link.term_id, []).append({"row": link, **link_payload(link)})
    terms = [t for t in pinpoints.usable_terms(proceeding) if t.id in links]
    show_kept((terms, "party_bound"))
    rulings = [{"row": t, "links": links[t.id]} for t in terms]
    return relief, rulings


def snapshot_rows(ctx, built: dict | None, steps: set[int]) -> dict:
    """The proof export's ``relief`` and ``rulings``. Whatever the audience may not see is left out and counted; a
    shareable export also leaves out the calculation, the notes and every review or outcome mark made in the app."""
    relief_rows, ruling_rows = export_rows(ctx.proceeding, built)
    private = ctx.private

    def cleared(kind: str, item: dict) -> bool:
        row = item["row"]
        ok = (not row.proposition_id or ctx.gate.proposition_ok(row.proposition)) and (
            not getattr(row, "inference_id", None) or row.inference_id in steps)
        if not ok:
            step = getattr(row, "inference_id", None)
            if (row.proposition_id and ctx.gate.proposition_said(row.proposition)) or (
                    step and step not in steps and step not in ctx.unsaid_steps):
                ctx.omit(kind, row.id)
            return False
        ctx.record(kind, row)
        if row.proposition_id:
            ctx.record("proposition", row.proposition)
        if getattr(row, "inference_id", None):
            ctx.record("inference_step", row.inference)
        return True

    def linked(item: dict) -> dict:
        out = {"label": item["target"]["label"]}
        if private:
            out |= {"note": item["note"], "review": f"link {ReviewStatus(item['review_status']).label.lower()}"}
        return out

    relief = []
    for r in relief_rows:
        row = r["row"]
        ctx.record("relief", row)
        out = {
            "local_id": row.local_id, "wording": row.wording, "kind_label": row.get_kind_display(),
            "amount": amount_text(row), "claims": r["claims"],
            "legal": [linked(b) for b in r["bases"] if b["kind"] == "legal" and cleared("relief_basis", b)],
            "factual": [linked(b) for b in r["bases"] if b["kind"] == "factual" and cleared("relief_basis", b)],
        }
        if private:
            out |= {"calculation": row.calculation, "status": RELIEF_STATUS_WORDS[row.status]}
        relief.append(out)
    rulings = []
    for r in ruling_rows:
        term = r["row"]
        if not ctx.gate._filing_ok(term.source_version):
            ctx.omit("order_term", term.id)
            continue
        targets = [linked(x) for x in r["links"] if cleared("ruling_link", x)]
        if not targets:
            continue
        ctx.record("order_term", term)
        rulings.append({
            "kind_label": RULING_WORDS[term.kind], "text": term.exact_text, "where": where_text(term),
            "scope": term.scope, "context": context_text(term), "links": targets,
        })
    return {"relief": relief, "rulings": rulings}


def terms_cleared(proceeding: Proceeding, gate, ids: set[int]) -> bool:
    """A frozen export that quotes these rulings may still be served."""
    if not ids:
        return True
    ok = {t.id for t in pinpoints.usable_terms(proceeding) if gate._filing_ok(t.source_version)}
    return ids <= ok


SNAPSHOT_KEY = [
    {"term": "Relief sought", "meaning": "A result a party asks for. It is not something the court has granted."},
    {"term": "Made by the court", "meaning": "The court's own words, with the order or reasons, the page or paragraph, "
                                             "its scope and the application it was made on."},
    {"term": "Link reviewed", "meaning": "A person checked the link in this app. That is not a court finding."},
]
