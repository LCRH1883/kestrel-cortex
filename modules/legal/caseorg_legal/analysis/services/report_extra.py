"""Report content beyond the event rows: places and things with their events, and transcript excerpts by witness.

Both read only what the report may show. Places and things list the already-cleared rows (an event left out for
the audience never appears under a thing). An excerpt is kept only when its transcript's version passes the
export gate (``snapshots.Gate.version_ok``: scope and review policy for the audience); one that does not is left
out and counted. Notes (a thing's notes, an excerpt's note) are private work product: only in a private report
with "notes" on, never in a shareable one.
"""

from __future__ import annotations

from collections import defaultdict

from caseorg_core.cases import things as things_svc
from caseorg_core.cases.thing_models import EventThing
from caseorg_core.transcripts import parser
from caseorg_core.transcripts.models import TranscriptLine

from . import snapshots

NO_WITNESS = "Witness not named"
MAX_EXCERPT_TEXT = 4000


def _notes_on(ctx: snapshots.Ctx, options: dict) -> bool:
    return bool(ctx.private and options.get("include_notes"))


def places_and_things(ctx: snapshots.Ctx, rows: list[dict], options: dict) -> list[dict]:
    """Each place or thing of the case linked to a chosen event, with those events (row numbers) and how."""
    n_by_event = {r["_event"]: r["n"] for r in rows}
    in_case = {t.id: t for t in things_svc.in_case(ctx.proceeding)}
    events: dict[int, dict[int, list[str]]] = defaultdict(dict)
    links = (EventThing.objects.filter(event_id__in=list(n_by_event), thing_id__in=list(in_case))
             .order_by("created_at", "id"))
    for link in links:
        labels = events[link.thing_id].setdefault(n_by_event[link.event_id], [])
        if link.get_involvement_display() not in labels:
            labels.append(link.get_involvement_display())
    out = []
    for thing_id, by_n in events.items():
        thing = in_case[thing_id]
        out.append({
            "name": thing.name, "kind": thing.kind, "kind_label": thing.get_kind_display(),
            "aliases": [a for a in thing.names() if a != thing.name], "address": thing.address,
            "notes": thing.notes if _notes_on(ctx, options) else "",
            "events": [{"n": n, "involvement": by_n[n]} for n in sorted(by_n)],
        })
    return sorted(out, key=lambda t: (t["kind_label"], t["name"].casefold()))


def transcript_excerpts(ctx: snapshots.Ctx, options: dict, filters: dict) -> list[dict]:
    """Excerpts of this case, grouped by witness (named witnesses first), each with page:line, side and issues."""
    from caseorg_legal.testimony.models import Excerpt

    qs = (Excerpt.objects.filter(proceeding=ctx.proceeding)
          .select_related("transcript__version", "transcript__witness").prefetch_related("issues__claim")
          .order_by("transcript__label", "from_page", "from_line", "id"))
    if filters.get("claim"):
        qs = qs.filter(issues__claim__local_id=filters["claim"]).distinct()
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in qs:
        t = e.transcript
        if not ctx.gate.version_ok(t.version):
            ctx.omit("excerpt", e.id)
            continue
        a, b = (e.from_page, e.from_line), (e.to_page, e.to_line)
        side = e.get_side_display() + (" (imported)" if e.imported else "")
        groups[t.witness.name if t.witness_id else NO_WITNESS].append({
            "transcript": t.label, "title": t.title, "cite": f"{t.label} {parser.range_label(a, b)}",
            "range": parser.range_label(a, b), "side": side,
            "issues": [i.claim.local_id for i in e.issues.all()],
            "note": e.note if _notes_on(ctx, options) else "",
            "text": _clip_lines(_lines_text(t, a, b)),
        })
    names = sorted((n for n in groups if n != NO_WITNESS), key=str.casefold)
    if NO_WITNESS in groups:
        names.append(NO_WITNESS)
    return [{"witness": n, "excerpts": groups[n]} for n in names]


def _clip_lines(text: str) -> str:
    """The excerpt's lines, one per line (as the transcript prints them), cut at the limit."""
    return text if len(text) <= MAX_EXCERPT_TEXT else text[: MAX_EXCERPT_TEXT - 1].rstrip() + "…"


def _lines_text(transcript, a: tuple[int, int], b: tuple[int, int]) -> str:
    lines = (TranscriptLine.objects.filter(transcript=transcript, page__gte=a[0], page__lte=b[0]).order_by("seq")
             .values_list("page", "line", "text"))
    return "\n".join(text for page, line, text in lines if a <= (page, line) <= b)
