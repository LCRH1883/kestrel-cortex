"""Inbox → AI suggestions: every AI suggestion for a case in one list, in one set of words.

``GET proceedings/<code>/inbox/suggestions?status=suggested|accepted|rejected|out_of_date|all``
-> ``{results: [row], counts: {suggested, accepted, rejected, out_of_date}, truncated}``, newest first.
``&count_only=1`` -> ``{suggested: n}`` without building the rows.
AI proposal and passage rows carry ``run``: the agent run that made them ("" when none), for the page's run filter.
AI proposal rows carry ``made_by``: ``rule`` for an evidence link a wording rule made, else ``ai``. Evidence links also
carry ``from``, the document label, as passages do.
Waiting rows carry ``checks``: ``{warnings, notes, codes, ran, first?}``, what a person should look at before accepting,
with the first warning's words (``services.suggestion_checks``). A row with a source that is not available here has none.
``GET .../inbox/suggestions/checks?key=proposal:12`` -> ``{key, found: [{code, level, short, text}], compared}``.
``can_tick`` marks the rows several of which may be accepted at once (``inbox_accept``).
``&run=<agent run id>`` keeps only that run's rows, so the counts say what each status holds for the run.

Each source keeps its own records, rules and review endpoints. This only reads them, through their own list
services (which apply the scope and policy checks: a passage outside the case's permitted evidence never
appears), and maps their statuses onto the Inbox's words:

- AI proposals (core ai): pending -> suggested; accepted; rejected; expired -> out_of_date.
- Passages (core ai snippets): candidate -> suggested; approved -> accepted; rejected; stale -> out_of_date.
- Analysis suggestions: proposed, needs_sources and unresolved -> suggested (with the reason in words);
  accepted; rejected.
- Case law (research proposals): pending -> suggested; accepted; rejected.

Identical bytes received separately stay separate evidence items. Their waiting link reviews for the same
proposition and passage are one row (the lowest label), listing the others as ``also_received_as``; a waiting
review whose passage is already linked through another item says so in ``status_note``.

Unknown proceedings answer 404.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import from_scan
from caseorg_core.ai.services import proposals as ai_proposals
from caseorg_core.ai.services import snippets as ai_snippets
from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy
from caseorg_core.transcripts import shown_words

from caseorg_legal.arguments.evidence_link_proposals import passage_key
from caseorg_legal.arguments.services import scoped_uses

from ..research import proposals as law_proposals
from . import inbox_accept
from .models import GraphSuggestion, LinkBasis
from .services import suggestion_checks
from .services import suggestions as analysis
from .services.link_makers import made_by

STATUSES = ("suggested", "accepted", "rejected", "out_of_date")
LIMIT = 300
DECIDED_LIMIT = 200  # decided AI proposals listed; waiting ones are always all listed

PROPOSAL_STATUS = {"pending": "suggested", "accepted": "accepted", "rejected": "rejected", "expired": "out_of_date"}
SNIPPET_STATUS = {"candidate": "suggested", "approved": "accepted", "rejected": "rejected", "stale": "out_of_date"}
ANALYSIS_STATUS = {
    "proposed": "suggested",
    "needs_sources": "suggested",
    "unresolved": "suggested",
    "accepted": "accepted",
    "rejected": "rejected",
}
ANALYSIS_NOTE = {"needs_sources": "More sources asked for", "unresolved": "Left unresolved"}
LAW_STATUS = {"pending": "suggested", "accepted": "accepted", "rejected": "rejected"}
SNIPPET_KIND = {
    "quote": "Quote",
    "summary": "Summary",
    "inference": "Inference",
    "translation": "Translation",
    "timeline_point": "Date for the chronology",
}

OPEN_STATUSES = [
    GraphSuggestion.Status.PROPOSED,
    GraphSuggestion.Status.NEEDS_SOURCES,
    GraphSuggestion.Status.UNRESOLVED,
]


def _by(row: dict) -> str:
    return " · ".join(x for x in (row.get("provider_name"), row.get("model_id")) if x)


def _short(text: str, n: int = 240) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _twin_folds(p: Proceeding, waiting: list[dict]) -> tuple[dict[int, list[str]], set[int], dict[int, str]]:
    """Group waiting link reviews of one proposition and one passage of identical bytes.

    Returns (kept proposal id -> other labels, folded proposal ids, proposal id -> label already linked)."""
    ids = [r["id"] for r in waiting if r["kind"] == Proposal.Kind.EVIDENCE_USE and r["payload"].get("link_basis")]
    if not ids:
        return {}, set(), {}
    bases = list(LinkBasis.objects.filter(proceeding=p, proposal_id__in=ids).select_related(
        "anchor__version__evidence_item",
    ))
    groups = defaultdict(list)
    for basis in bases:
        groups[(basis.proposition_id, passage_key(basis.anchor))].append(basis)
    linked = defaultdict(set)
    uses = scoped_uses(p, proposition_id__in={b.proposition_id for b in bases}, anchor__isnull=False).select_related(
        "anchor__version__evidence_item",
    )
    for use in uses:
        linked[(use.proposition_id, passage_key(use.anchor))].add(
            (use.anchor.version_id, use.anchor.version.evidence_item.label),
        )
    kept, folded, already = {}, set(), {}
    for key, rows in groups.items():
        rows.sort(key=lambda b: (b.anchor.version.evidence_item.label, b.proposal_id))
        for basis in rows:
            other = sorted(label for version, label in linked.get(key, ()) if version != basis.anchor.version_id)
            if other:
                already[basis.proposal_id] = ", ".join(other)
        first, *rest = rows
        if rest:
            kept[first.proposal_id] = sorted({b.anchor.version.evidence_item.label for b in rest})
            folded.update(b.proposal_id for b in rest)
    return kept, folded, already


def _deadline_line(r: dict) -> str:
    """The date and the words it came from: the titles of suggested dates come from a short list, so they repeat."""
    if r["kind"] != Proposal.Kind.DEADLINE or not r["payload"].get("date") or not r["citations"]:
        return ""
    day = date.fromisoformat(r["payload"]["date"])
    when = ", ".join(filter(None, [f"{day.day} {day:%b %Y}", r["payload"].get("time")]))
    quote = r["citations"][0].get("quote", "")
    return _short(f"{when} · “{quote}”" if quote else when)


def _proposal_rows(user, p: Proceeding, run="", claim="") -> tuple[list[dict], bool]:
    """Every waiting AI proposal (the sidebar counts them all), and the newest decided ones up to a limit."""
    ids = LinkBasis.objects.filter(
        proceeding=p, claim__proceeding=p, claim__local_id=claim,
    ).values("proposal_id") if claim else None
    waiting = ai_proposals.list_proposals(
        user, p, status=Proposal.Status.PENDING, run_id=run, limit=None, proposal_ids=ids,
    )
    decided = ai_proposals.list_proposals(
        user, p, exclude_status=Proposal.Status.PENDING, run_id=run, limit=DECIDED_LIMIT + 1, proposal_ids=ids,
    )
    truncated = len(decided) > DECIDED_LIMIT
    kept, folded, already = _twin_folds(p, waiting)
    rows = [*(row for row in waiting if row["id"] not in folded), *decided[:DECIDED_LIMIT]]
    rules = dict(LinkBasis.objects.filter(
        proceeding=p, proposal_id__in=[r["id"] for r in rows if r["payload"].get("link_basis")],
    ).values_list("proposal_id", "rule"))
    out = []
    for r in rows:
        note = ""
        if r["id"] in already:
            note = f"Already linked through {already[r['id']]}, the same file"
        elif r["id"] in kept:
            note = f"Also received as {', '.join(kept[r['id']])}"
        title = r["title"]
        if r["kind"] == Proposal.Kind.EVIDENCE_USE and r["payload"].get("link_basis"):
            title = f'{r["payload"]["proposition_local_id"]} · {r["payload"]["role"]} · {r["title"]}'
        out.append({
            "key": f"proposal:{r['id']}", "source": "proposal", "source_label": "Evidence link" if r["payload"].get("link_basis") else "AI proposal", "id": r["id"],
            "title": title, "kind_label": r.get("kind_label") or r.get("kind", ""),
            "status": PROPOSAL_STATUS.get(r["status"], "suggested"), "status_note": note,
            **({"also_received_as": kept[r["id"]]} if r["id"] in kept else {}),
            "can_tick": inbox_accept.proposal_can_be_ticked(r),
            "summary": _deadline_line(r) or _short(r.get("rationale", "")), "created_at": r["created_at"], "by": _by(r),
            "run": r.get("run_id") or "",
            "made_by": made_by(rules[r["id"]], r["rationale"]) if r["id"] in rules else "ai",
            **({"from": r["citations"][0]["label"]} if r["id"] in rules and r["citations"] else {}),
            "open": f"/c/{p.code}/suggestions?show=all&sel=proposal:{r['id']}", "item": r,
        })
    return out, truncated


def _snippet_rows(user, p: Proceeding, run="") -> list[dict]:
    out = []
    for r in ai_snippets.list_snippets(user, p, destination=policy.UI, run_id=run):
        labels = ", ".join(dict.fromkeys(a["label"] for a in r.get("anchors", [])))
        out.append({
            "key": f"snippet:{r['id']}", "source": "snippet", "source_label": "Passage", "id": r["id"],
            "title": _short(r.get("explanation") or r.get("verbatim_text", ""), 120) or f"Passage from {labels}",
            "kind_label": SNIPPET_KIND.get(r.get("kind", ""), r.get("kind", "")),
            "status": SNIPPET_STATUS.get(r["status"], "suggested"), "status_note": "",
            "summary": _short(r.get("verbatim_text", "")), "created_at": r["created_at"], "by": _by(r),
            "from": labels, "run": r.get("run_id") or "", "can_tick": inbox_accept.snippet_can_be_ticked(r),
            "open": f"/c/{p.code}/suggestions?show=all&sel=snippet:{r['id']}", "item": r,
        })
    return out


def _analysis_rows(user, p: Proceeding) -> tuple[list[dict], bool]:
    data = analysis.list_suggestions(p, user, status="all", include_waiting=True)
    out = []
    for r in data["results"]:
        out.append({
            "key": f"analysis:{r['local_id']}", "source": "analysis", "source_label": "Link or fact",
            "id": r["id"], "ref": r["local_id"], "title": r["title"], "kind_label": r.get("kind_label", ""),
            "status": ANALYSIS_STATUS.get(r["status"], "suggested"),
            "status_note": ANALYSIS_NOTE.get(r["status"], ""),
            "summary": "", "created_at": r["created_at"], "by": r.get("origin_label", ""),
            "problems": r.get("problem_count", 0),
            "open": f"/c/{p.code}/analysis/suggestions?status=all&sel={r['local_id']}",
        })
    return out, bool(data.get("truncated"))


def _law_rows(p: Proceeding) -> list[dict]:
    out = []
    for r in law_proposals.list_proposals(p, status="all"):
        title = " · ".join(x for x in (r.get("name"), r.get("citation")) if x)
        out.append({
            "key": f"law:{r['id']}", "source": "law", "source_label": "Case law", "id": r["id"],
            "title": title or "Case law", "kind_label": "Case law",
            "status": LAW_STATUS.get(r["status"], "suggested"), "status_note": "",
            "summary": _short(r.get("why", "")), "created_at": r["created_at"], "by": _by(r),
            "for": (r.get("claim") or {}).get("local_id", ""),
            "open": f"/c/{p.code}/authorities?view=proposals&pf=all&prop={r['id']}",
        })
    return out


def _show_words(p: Proceeding, rows: list[dict]) -> None:
    """A transcript's lines without the file's line numbers, beside the quotes. For showing only."""
    passages = [row for row in rows if row["source"] == "snippet"]
    proposals = [row["item"] for row in rows if row["source"] == "proposal"]
    from_scan.mark(p, proposals)
    shown_words.fill(p, [*((item, "citations") for item in proposals),
                         *((row["item"], "anchors") for row in passages)])
    for row in passages:
        s, anchors = row["item"], row["item"]["anchors"]
        # A passage may join several (scope.authoritative_quote). One that is not simply those keeps its stored words.
        if any("words" in a for a in anchors) and s["verbatim_text"] == "\n\n".join(a["quote"] for a in anchors):
            s["words"] = "\n\n".join(a.get("words") or a["quote"] for a in anchors)
            row["summary"] = _short(s["words"])
            if not s.get("explanation"):
                row["title"] = _short(s["words"], 120)


def suggested_count(user, p: Proceeding) -> int:
    """How many suggestions wait for a decision, from each source's cheapest count."""
    waiting = ai_proposals.list_proposals(user, p, status=Proposal.Status.PENDING, limit=None)
    return (
        len(waiting) - len(_twin_folds(p, waiting)[1])
        + ai_snippets.candidate_count(user, p)
        + analysis.visible_queue(p, user).filter(status__in=OPEN_STATUSES).count()
        + law_proposals.pending_count(p)
    )


def all_rows(user, p: Proceeding, run="") -> tuple[list[dict], bool]:
    found, truncated = ([], False) if run else _analysis_rows(user, p)
    proposals, more_decided = _proposal_rows(user, p, run)
    rows = [*proposals, *_snippet_rows(user, p, run), *found, *([] if run else _law_rows(p))]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows, truncated or more_decided


@api_view(["GET"])
def inbox_suggestions(request: Request, code: str) -> Response:
    p = Proceeding.objects.filter(code=code).first()
    if p is None:
        return Response({"detail": "No such case."}, status=404)
    q = request.query_params
    run = (q.get("run") or "").strip()
    count_only = q.get("count_only") in ("1", "true")
    claim = (q.get("link_claim") or "").strip()
    if count_only and not run and not claim:
        return Response({"suggested": suggested_count(request.user, p)})
    status = q.get("status") or "suggested"
    if status != "all" and status not in STATUSES:
        return Response({"detail": f"'status' must be one of: all, {', '.join(STATUSES)}."}, status=400)
    if claim:
        rows, truncated = _proposal_rows(request.user, p, run, claim)
        rows = [row for row in rows if row["item"]["kind"] == Proposal.Kind.EVIDENCE_USE
                and claim in row["item"]["payload"].get("claim_local_ids", [])]
        rows.sort(key=lambda row: (row["item"]["payload"].get("proposition_local_id", ""),
                                   row["item"]["payload"].get("anchor_id", 0)))
    else:
        rows, truncated = all_rows(request.user, p, run)
    counts = {s: 0 for s in STATUSES}
    for r in rows:
        counts[r["status"]] += 1
    if count_only:
        return Response({"suggested": counts["suggested"]})
    chosen = rows if status == "all" else [r for r in rows if r["status"] == status]
    # Never let the history limit bury a waiting decision, even in Everything.
    listed = [row for i, row in enumerate(chosen) if i < LIMIT or row["status"] == "suggested"]
    suggestion_checks.add_to(request.user, p, listed)
    _show_words(p, listed)  # last: the checks read the quotes as stored
    return Response({
        "results": listed,
        "counts": counts,
        "truncated": truncated or len(chosen) > len(listed),
    })


@api_view(["GET"])
def suggestion_check(request: Request, code: str) -> Response:
    """What to look at before accepting one waiting suggestion, worked out now."""
    p = Proceeding.objects.filter(code=code).first()
    if p is None:
        return Response({"detail": "No such case."}, status=404)
    key = request.query_params.get("key") or ""
    findings = suggestion_checks.for_keys(request.user, p, [key]).get(key)
    if findings is None:
        return Response({"detail": "No such suggestion waiting in this case."}, status=404)
    return Response(suggestion_checks.payload(key, findings))
