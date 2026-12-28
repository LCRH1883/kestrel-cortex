"""Analysis overview dashboard: plain lists of what to look at next.

``overview(primary, compare, mode=)`` returns ``OverviewResponse`` sections. Each section counts rows the
proceeding (and, with compare, the compared cases under the union/strict rule of the relationship map) may see,
lists at most ``ROWS`` of them and links to a filtered view. Nothing here is a finding, a score or a ranking of
legal strength: structural indicators come from the key-events metrics service as raw connectivity, the user's
priorities are shown as the user recorded them, and "potential" inconsistencies are prompts to look again.

The key-events metrics (``services.metrics``) are imported lazily: when unavailable, the sections that need them
are empty with a note, and everything else still works.
"""

from __future__ import annotations

from urllib.parse import urlencode

from caseorg_core.cases.models import Proceeding

from ..models import KeyEventReview, SourceOriginGroup
from . import gaps as gap_services
from .coverage import coverage
from .reasoning_flags import load

ROWS = 8
PRIORITY_ORDER = {p: i for i, p in enumerate(KeyEventReview.Priority.values)}


def _clip(text: str, limit: int = 100) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


class _Href:
    def __init__(self, code: str, compare: list[str], mode: str):
        self.code = code
        self.ctx = [("compare", c) for c in compare] + ([("mode", "strict")] if mode == "strict" else [])

    def __call__(self, tab: str, *params, ctx: bool = True) -> str:
        q = (list(self.ctx) if ctx else []) + [(k, str(v)) for k, v in params if v not in (None, "")]
        return f"/c/{self.code}/analysis/{tab}" + (f"?{urlencode(q)}" if q else "")


def _section(key: str, title: str, rows: list[dict], href: str, *, count: int | None = None,
             note: str | None = None) -> dict:
    count = len(rows) if count is None else count
    out = {"key": key, "title": title, "count": count, "truncated": count > min(len(rows), ROWS),
           "href": href, "rows": rows[:ROWS]}
    if note:
        out["note"] = note
    return out


def _events(primary: Proceeding, views, strict: bool) -> list[dict]:
    """Event payloads (chronology.services.event_payload) visible under the compare/mode rule, by date."""
    from caseorg_core.chronology.services import _events_qs, event_payload, sort_key

    ids = [v.proceeding.id for v in views]
    out = []
    for event in _events_qs().filter(links__proceeding_id__in=ids).distinct():
        payload = event_payload(event, views, views[0], strict=strict)
        if payload is not None:
            out.append(payload)
    out.sort(key=sort_key)
    return out


def _metrics(primary: Proceeding, compare: list[Proceeding], mode: str) -> dict | None:
    try:
        from . import metrics

        return metrics.key_events(primary, compare, mode=mode, sort="issue_coverage",
                                  limit=getattr(metrics, "MAX_LIMIT", 500))
    except (ImportError, AttributeError, TypeError):
        return None


def overview(primary: Proceeding, compare: list[Proceeding] | None = None, *, mode: str = "union") -> dict:
    from .projection import make_views

    compare = list(compare or [])
    strict = mode == "strict"
    pv, views = make_views(primary, compare)
    codes = [v.code for v in views]
    href = _Href(primary.code, codes[1:], "strict" if strict else "union")
    r = load(primary)
    events = _events(primary, views, strict)
    sections = []

    # ---- priority: the user's own reviews, as recorded (never derived)
    visible_events = {e["id"]: e for e in events if primary.code in e["cases"]}
    reviews = []
    for rev in KeyEventReview.objects.filter(proceeding=primary).select_related("incident", "event"):
        if rev.event_id:
            if rev.event_id not in visible_events:
                continue
            label = _clip(visible_events[rev.event_id]["description"])
            link = href("key-events", ("event", rev.event_id), ("sort", "priority"))
        else:
            label = _clip(f"{rev.incident.local_id} {rev.incident.label}")
            link = href("key-events", ("incident", rev.incident.local_id), ("sort", "priority"))
        detail = rev.get_priority_display() + (f" — {_clip(rev.explanation, 80)}" if rev.explanation else "")
        reviews.append((PRIORITY_ORDER.get(rev.priority, 99), rev.id,
                        {"id": f"review:{rev.id}", "label": label, "detail": detail, "href": link}))
    reviews.sort(key=lambda t: t[:2])
    sections.append(_section("priority", "Your priorities", [t[2] for t in reviews],
                             href("key-events", ("sort", "priority"))))

    # ---- key events and bridges: raw indicators from the metrics service
    m = _metrics(primary, compare, "strict" if strict else "union")
    if m is None:
        note = "Connection indicators are not available yet."
        sections.append(_section("key_events", "Events linked to the most issues", [],
                                 href("key-events", ("sort", "issue_coverage")), note=note))
        bridges_section = _section("bridges", "Events connecting otherwise separate parts", [],
                                   href("key-events", ("sort", "articulation")), note=note)
    else:
        covered = []
        bridges = []
        for row in m["rows"]:
            cov = row["metrics"]["issue_coverage"]
            n_claims = len(cov["direct_claims"]) + len(cov["indirect_claims"])
            n_elements = len(cov["direct_elements"])
            level = [x["claim"] for x in cov.get("claim_level") or []]  # listed apart, never merged into elements
            n_level = len(level)
            ev = row["event"]
            link = href("key-events", ("event", ev["id"]))
            if n_claims or n_elements or n_level:
                detail = f"Linked to {_plural(n_claims, 'allegation')} and {_plural(n_elements, 'element')}"
                if n_level:
                    detail += f"; allegation-level, no element: {', '.join(level)}"
                covered.append({"id": f"event:{ev['id']}", "label": _clip(ev["description"]),
                                "detail": detail, "href": link})
            inc = row["metrics"]["bridges_incidents"]
            if len(inc) >= 2 or row["metrics"]["articulation"]:
                parts = []
                if len(inc) >= 2:
                    parts.append("connects " + ", ".join(inc))
                if row["metrics"]["articulation"]:
                    parts.append("disconnects parts of this projection if removed")
                bridges.append({"id": f"event:{ev['id']}", "label": _clip(ev["description"]),
                                "detail": ("; ".join(parts)).capitalize() + " (a structural indicator only)",
                                "href": link})
        sections.append(_section("key_events", "Events linked to the most issues", covered,
                                 href("key-events", ("sort", "issue_coverage"))))
        bridges_section = _section("bridges", "Events connecting otherwise separate parts", bridges,
                                   href("key-events", ("sort", "articulation")))

    # ---- multi-case
    if len(views) < 2:
        sections.append(_section("multi_case", "Events shared between cases", [],
                                 href("key-events", ("sort", "cross_case")),
                                 note="Compare cases to list events shared between them"))
    else:
        shared = [e for e in events if len(e["cases"]) >= 2]
        sections.append(_section("multi_case", "Events shared between cases", [
            {"id": f"event:{e['id']}", "label": _clip(e["description"]),
             "detail": f"{e['date_label'] or 'Date unknown'} · visible in {', '.join(e['cases'])}",
             "href": href("timeline", ("event", e["id"]))}
            for e in shared
        ], href("key-events", ("sort", "cross_case"))))
    sections.append(bridges_section)

    # ---- gaps of the primary proceeding (work product of one case)
    all_gaps = gap_services.derive_all(primary, reasoning=r)
    unsupported = [g for g in all_gaps if g["type"] == "unsupported_element"]
    sections.append(_section("unsupported_elements", "Elements without supporting propositions", [
        {"id": g["key"], "label": g["target"]["label"], "detail": "No active link marked Supports or Necessary",
         "href": g["target"]["href"]} for g in unsupported
    ], href("gaps", ("type", "unsupported_element"), ctx=False)))

    # ---- disputed chronology
    disputed_rows = []
    rel_seen: set[int] = set()
    for e in events:
        if e["disputed"]:
            disputed_rows.append({"id": f"event:{e['id']}", "label": _clip(e["description"]),
                                  "detail": f"{e['date_label'] or 'Date unknown'} · accounts differ",
                                  "href": href("timeline", ("event", e["id"]))})
    for e in events:
        for rel in e["relations"]:
            if rel["dispute_state"] == "disputed" and rel["id"] not in rel_seen and rel["direction"] == "out":
                rel_seen.add(rel["id"])
                disputed_rows.append({
                    "id": f"relation:{rel['id']}",
                    "label": _clip(f"{e['description']} — {rel['kind_label'].lower()} — {rel['other']['description']}"),
                    "detail": "Relationship marked disputed",
                    "href": href("map", ("root", f"event:{e['id']}"), ("sel", f"rel:{rel['id']}")),
                })
    sections.append(_section("disputed_chronology", "Disputed chronology", disputed_rows,
                             href("timeline")))

    # ---- common sources
    sections.append(_common_sources(primary, r, href))

    # ---- potential inconsistencies
    contra = []
    by_prop: dict[int, set[str]] = {}
    prop_obj = {}
    for u in r.uses.values():
        if u.proposition_id:
            by_prop.setdefault(u.proposition_id, set()).add(u.direction)
            prop_obj[u.proposition_id] = u.proposition
    for pid in sorted(by_prop, key=lambda i: gap_services.natural(prop_obj[i].local_id)):
        if {"supports", "contradicts"} <= by_prop[pid]:
            p = prop_obj[pid]
            contra.append({"id": f"prop:{pid}", "label": _clip(f"{p.local_id} {p.text}"),
                           "detail": "Potential inconsistency: supporting and contradicting sources recorded",
                           "href": href("matrix", ("proposition", p.local_id), ctx=False)})
    for e in events:
        if e["competing_count"]:
            contra.append({"id": f"event:{e['id']}", "label": _clip(e["description"]),
                           "detail": f"Potential inconsistency: {_plural(e['competing_count'], 'competing account')}",
                           "href": href("timeline", ("event", e["id"]))})
    sections.append(_section("contradictions", "Potential inconsistencies to review", contra, href("matrix", ctx=False)))

    # ---- unreviewed graph suggestions
    rels = {rel["id"] for e in events for rel in e["relations"] if rel["review_status"] == "proposed"}
    steps = [s for s in r.steps.values() if s.review_status == "proposed"]
    challenges = [c for c in r.challenges.values() if c.review_status == "proposed"]
    drafts = [u for u in r.uses.values() if u.review_status == "draft"]
    groups = [g for g in _visible_groups(primary, r) if g.review_status == SourceOriginGroup.ReviewStatus.PROPOSED]
    unreviewed = [
        row for row in (
            ("relations", len(rels), "event relationship", href("map")),
            ("steps", len(steps), "reasoning step", href("proof", ctx=False)),
            ("challenges", len(challenges), "challenge", href("proof", ctx=False)),
            ("uses", len(drafts), "draft evidence link", href("matrix", ctx=False)),
            ("origins", len(groups), "proposed source-origin group", href("gaps", ("type", "provenance"), ctx=False)),
        ) if row[1]
    ]
    sections.append(_section("unreviewed", "Unreviewed graph suggestions", [
        {"id": f"unreviewed:{k}", "label": _plural(n, noun), "detail": "Not yet reviewed", "href": h}
        for k, n, noun, h in unreviewed
    ], href("map"), count=sum(n for _, n, _, _ in unreviewed)))

    # ---- missing paper
    missing = [g for g in all_gaps if g["type"] == "missing_binder"]
    has_binders = primary.binders.exists()
    sections.append(_section("missing_paper", "Cited pages without a binder placement", [
        {"id": g["key"], "label": g["target"]["label"], "detail": "No binder placement in this proceeding",
         "href": g["target"]["href"]} for g in missing
    ], href("gaps", ("type", "missing_binder"), ctx=False),
        note=None if has_binders else "No binders yet in this proceeding"))

    # ---- open gaps by type
    from caseorg_core.tasks.models import Task

    tasks = {t.gap_key: t for t in Task.objects.filter(proceeding=primary).exclude(gap_key="")}
    open_counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    for g in all_gaps:
        t = tasks.get(g["key"])
        if t is None or t.status in Task.OPEN_STATUSES:
            open_counts[g["type"]] = open_counts.get(g["type"], 0) + 1
            labels[g["type"]] = g["type_label"]
    sections.append(_section("gaps", "Open gaps", [
        {"id": f"gap:{t}", "label": labels[t], "detail": _plural(open_counts[t], "open gap"),
         "href": href("gaps", ("type", t), ctx=False)}
        for t in gap_services.TYPE_ORDER if t in open_counts
    ], href("gaps", ctx=False), count=sum(open_counts.values())))

    order = ("priority", "key_events", "multi_case", "bridges", "unsupported_elements", "disputed_chronology",
             "common_sources", "contradictions", "unreviewed", "missing_paper", "gaps")
    sections.sort(key=lambda s: order.index(s["key"]))
    return {
        "cases": codes,
        "mode": "strict" if strict else "union",
        "coverage": coverage(primary, reasoning=r),
        "sections": sections,
    }


def _visible_groups(primary: Proceeding, r) -> list:
    """Origin groups of this proceeding with at least one visible member (a hidden member is never counted)."""
    groups = SourceOriginGroup.objects.filter(proceeding=primary).prefetch_related("members").order_by("id")
    return [g for g in groups if any(r.sc.item_visible(m.evidence_item_id) for m in g.members.all())]


def _common_sources(primary: Proceeding, r, href) -> dict:
    rows = []
    for g in sorted(_visible_groups(primary, r), key=lambda g: gap_services.natural(g.local_id)):
        n = sum(1 for m in g.members.all() if r.sc.item_visible(m.evidence_item_id))
        rows.append({"id": f"origin:{g.local_id}", "label": _clip(f"{g.local_id} {g.label}"),
                     "detail": f"{g.get_review_status_display()} · {_plural(n, 'item')}",
                     "href": href("gaps", ("type", "provenance"), ("origin", g.local_id), ctx=False)})
    note = None
    try:
        from . import origins

        candidates = origins.candidates(primary)
    except (ImportError, AttributeError):
        candidates = []
        note = "Possible common origins are not listed yet."
    settled = set(SourceOriginGroup.objects.filter(proceeding=primary).exclude(
        review_status=SourceOriginGroup.ReviewStatus.PROPOSED).values_list("local_id", flat=True))
    for c in candidates:
        if c.get("counted_once") or (c.get("group") and c["group"] in settled):
            continue
        items = [i for i in c.get("items") or [] if r.sc.item_visible(i.get("id"))]
        if len(items) < 2:
            continue
        rows.append({"id": f"candidate:{c['key']}", "label": ", ".join(i["label"] for i in items),
                     "detail": f"Possible common origin to review: {c.get('message') or c.get('reason')}",
                     "href": href("gaps", ("type", "provenance"), ctx=False)})
    return _section("common_sources", "Common sources", rows, href("gaps", ("type", "provenance"), ctx=False),
                    note=note)
