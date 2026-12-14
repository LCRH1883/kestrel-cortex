"""Incident context finders: earlier context, later accounts, common evidence.

Read-only suggestions for the incident workspace. Each finder starts from what
the incident's proceeding may see of its members (incidents.workspace), narrows
candidates with one bulk query, loads them with chronology's prefetching
queryset, and re-checks every reason under chronology.services.View, so:

- an event appears only when it is linked to the proceeding;
- a "shares source" reason needs an account visible in the proceeding on BOTH
  sides (a hidden account never supplies a source, a party or a date);
- a relation counts only when chronology would show it in the proceeding.

Wording is neutral: rows say what is shared ("Shares source EV-0042 p. 5",
"Lee took part"), never that one event caused another. A suggested role is
only a starting point for the user.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount, Precision, format_date
from caseorg_core.chronology.services import View, _events_qs, _source_payload, event_payload

from ..models import Incident, IncidentEvent
from .common import AnalysisError
from .incidents import (
    Workspace,
    account_anchor,
    date_sort_key,
    event_brief,
    pages_label,
    period_end,
    source_label,
    workspace,
)

MAX_ROWS = 50
MAX_CANDIDATES = 1000
KINDS = ("earlier", "later", "common")
NOT_FOUND = "No such record in this proceeding."


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _clip(text: str, limit: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ------------------------------------------------------------------ what the members touch


class Footprint:
    """Parties, passages and related events of the incident's members, as the proceeding sees them."""

    def __init__(self, ws: Workspace):
        self.member_ids = {m.event_id for m in ws.members}
        self.parties: dict[int, str] = {}  # party id -> display name
        self.anchors = ws.anchors()  # anchor id -> source row (visible accounts only)
        # other event id -> [(relation row, direction relative to the member)]
        self.related: dict[int, list[tuple[dict, str]]] = {}
        for m in ws.members:
            event = ws.events[m.event_id]
            for r in event.roles.all():
                self.parties[r.party_id] = r.party.display_name
            for acc in event.accounts.all():
                if acc.party_id and ws.view.account_visible(acc):
                    self.parties[acc.party_id] = acc.party.display_name
            for r in ws.payloads[m.event_id]["relations"]:
                if r["other"]["id"] not in self.member_ids:
                    self.related.setdefault(r["other"]["id"], []).append((r, r["direction"]))

    def candidate_q(self) -> Q:
        anchors = list(self.anchors)
        q = Q(id__in=list(self.related))
        if self.parties:
            q |= Q(roles__party_id__in=list(self.parties)) | Q(accounts__party_id__in=list(self.parties))
        if anchors:
            q |= Q(accounts__anchor_id__in=anchors) | Q(accounts__evidence_use__anchor_id__in=anchors)
        return q


def _reasons(event: Event, payload: dict, view: View, fp: Footprint) -> tuple[list[str], set[str]]:
    """Why a candidate is shown, from rows visible in the proceeding only; and relation directions."""
    why: list[str] = []
    seen_sources: set[int] = set()
    for acc in event.accounts.all():
        if not view.account_visible(acc):
            continue
        anchor = account_anchor(acc)
        if anchor is not None and anchor.id in fp.anchors and anchor.id not in seen_sources:
            seen_sources.add(anchor.id)
            why.append(f"Shares source {source_label(fp.anchors[anchor.id])}")
    took_part = []
    for r in event.roles.all():
        if r.party_id in fp.parties and r.party_id not in took_part:
            took_part.append(r.party_id)
    for pid in took_part:
        why.append(f"{fp.parties[pid]} took part")
    gave = []
    for acc in event.accounts.all():
        if acc.party_id in fp.parties and acc.party_id not in took_part and acc.party_id not in gave \
                and view.account_visible(acc):
            gave.append(acc.party_id)
    for pid in gave:
        why.append(f"{fp.parties[pid]} gave an account")
    directions: set[str] = set()
    visible_rel_ids = {r["id"] for r in payload["relations"]}
    for rel, direction in fp.related.get(event.id, []):
        if rel["id"] not in visible_rel_ids:
            continue
        directions.add(direction)
    if directions:
        why.append("Has a recorded relationship with an event in this incident")
    return why, directions


def _candidates(ws: Workspace, fp: Footprint, date_q: Q) -> list[tuple[Event, dict]]:
    proceeding = ws.incident.proceeding
    ids = list(
        Event.objects.filter(links__proceeding=proceeding).exclude(id__in=fp.member_ids)
        .exclude(precision=Precision.UNKNOWN).filter(date_q).filter(fp.candidate_q())
        .values_list("id", flat=True).distinct()[:MAX_CANDIDATES]
    )
    out = []
    for e in _events_qs().filter(id__in=ids):
        payload = event_payload(e, [ws.view], ws.view)
        if payload is not None:
            out.append((e, payload))
    return out


def _event_rows(ws: Workspace, fp: Footprint, date_q: Q, *, toward_member: str, near_first_reverse: bool,
                linked_role: str) -> tuple[list[dict], int]:
    rows = []
    for e, payload in _candidates(ws, fp, date_q):
        why, directions = _reasons(e, payload, ws.view, fp)
        if not why:
            continue
        rows.append((date_sort_key(e, e.id), {
            "type": "event",
            "event": event_brief(e, payload),
            "why": why,
            # A recorded relation running toward (earlier) or away from (later) the incident.
            "suggested_role": linked_role if toward_member in directions else "context",
        }))
    rows.sort(key=lambda r: r[0], reverse=near_first_reverse)
    return [r for _, r in rows], len(rows)


# ------------------------------------------------------------------ finders


def find_earlier(ws: Workspace) -> dict:
    first, _ = ws.bounds()
    if first is None:
        return {"reference": None, "results": [], "total": 0}
    fp = Footprint(ws)
    # Relation "in" on the member's side means the candidate points at the member.
    rows, total = _event_rows(ws, fp, Q(date_start__lt=first), toward_member="in", near_first_reverse=True,
                              linked_role="contributing")
    return {"reference": {"date": first, "label": "Before the first core date"}, "results": rows, "total": total}


def _later_accounts(ws: Workspace) -> list[tuple[tuple, dict]]:
    out = []
    for m in ws.members:
        event = ws.events[m.event_id]
        end = period_end(event)
        for acc in event.accounts.all():
            if not ws.view.account_visible(acc):
                continue
            later_date = acc.recorded_on is not None and end is not None and acc.recorded_on > end
            if not (later_date or acc.relation == EventAccount.Relation.LATER_ACCOUNT):
                continue
            src = _source_payload(acc, ws.view)
            why = [f"Account of “{_clip(event.description)}”"]
            if acc.recorded_on:
                why.append(f"Recorded {format_date(acc.recorded_on, Precision.DAY)}, after the date it describes"
                           if later_date else f"Recorded {format_date(acc.recorded_on, Precision.DAY)}")
            if src:
                why.append(f"Cites {source_label(src)}")
            if acc.party_id:
                why.append(f"Given by {acc.party.display_name}")
            row = {
                "type": "account",
                "account": {
                    "id": acc.id, "relation": acc.relation, "relation_label": acc.get_relation_display(),
                    "recorded_on": acc.recorded_on,
                    "party": {"id": acc.party.id, "name": acc.party.name} if acc.party_id else None,
                    "source_text": acc.source_text, "wording": acc.wording, "date_label": acc.date_label,
                    "source": {k: v for k, v in src.items() if k != "use"} if src else None,
                },
                "event": event_brief(event, ws.payloads[event.id]),
                "membership_id": m.id,
                "why": why,
                "suggested_role": None,
            }
            # By when the account was made; an account without that date goes last.
            out.append(((acc.recorded_on is None, acc.recorded_on or date.max, acc.id), row))
    return out


def find_later(ws: Workspace) -> dict:
    _, last = ws.bounds()
    accounts = _later_accounts(ws)
    events: list[dict] = []
    if last is not None:
        fp = Footprint(ws)
        events, _ = _event_rows(ws, fp, Q(date_start__gt=last), toward_member="out", near_first_reverse=False,
                                linked_role="aftermath")
    accounts.sort(key=lambda r: r[0])
    rows = [r for _, r in accounts] + events
    return {"reference": {"date": last, "label": "After the last core date"} if last else None,
            "results": rows, "total": len(rows)}


def find_common(ws: Workspace, views: list[View], *, strict: bool) -> dict:
    """Other incidents whose visible members cite a passage this incident's visible members cite."""
    anchors = ws.anchors()
    primary = ws.view
    if not anchors:
        return {"reference": None, "results": [], "total": 0}
    if strict:
        views = [primary]  # only this proceeding's own incidents
    by_proc = {v.proceeding.id: v for v in views}
    ids = list(anchors)
    memberships = list(
        IncidentEvent.objects.filter(incident__proceeding_id__in=list(by_proc))
        .exclude(incident=ws.incident)
        .filter(Q(event__accounts__anchor_id__in=ids) | Q(event__accounts__evidence_use__anchor_id__in=ids))
        .select_related("incident__proceeding").distinct()[:MAX_CANDIDATES]
    )
    events = {e.id: e for e in _events_qs().filter(id__in={m.event_id for m in memberships})}
    found: dict[int, dict] = {}
    for m in memberships:
        inc = m.incident
        view = by_proc[inc.proceeding_id]
        event = events.get(m.event_id)
        # Membership counts only while the event is visible in the incident's own proceeding.
        if event is None or not view.event_visible(event):
            continue
        for acc in event.accounts.all():
            anchor = account_anchor(acc)
            if anchor is None or anchor.id not in anchors or not view.account_visible(acc):
                continue
            row = found.setdefault(inc.id, {"incident": inc, "shared": {}})
            row["shared"].setdefault(anchor.id, set()).add(event.id)
    results = []
    for inc_id in sorted(found, key=lambda i: (found[i]["incident"].proceeding_id != primary.proceeding.id,
                                               found[i]["incident"].proceeding.code, i)):
        inc = found[inc_id]["incident"]
        shared = []
        order = sorted(found[inc_id]["shared"], key=lambda a: (anchors[a]["label"], anchors[a]["page_start"] or 0, a))
        for anchor_id in order:
            src = anchors[anchor_id]
            shared.append({"anchor_id": anchor_id, "label": src["label"], "version": src["version"],
                           "pages": pages_label(src["page_start"], src["page_end"]),
                           "events": sorted(found[inc_id]["shared"][anchor_id]),
                           "this_events": src["events"]})
        case = inc.proceeding.code
        href = f"/c/{primary.code}/analysis/map?root=incident:{ws.incident.id}&root=incident:{inc.id}"
        if case != primary.code:
            href += f"&compare={case}"
        results.append({
            "incident": {"id": inc.id, "local_id": inc.local_id, "label": inc.label, "case": case},
            "shared": shared,
            "why": [f"Shares source {source_label(anchors[s['anchor_id']])}" for s in shared],
            "map_href": href,
        })
    return {"reference": None, "results": results, "total": len(results)}


def find(proceeding: Proceeding, local_id: str, kind: str, *, compare: list[Proceeding] | None = None,
         mode: str = "union") -> dict:
    inc = Incident.objects.select_related("proceeding").filter(proceeding=proceeding, local_id=local_id).first()
    if inc is None:
        raise not_found()
    ws = workspace(inc)
    strict = mode == "strict"
    views = [ws.view] + [View(p) for p in (compare or []) if p.id != proceeding.id]
    if kind == "earlier":
        out = find_earlier(ws)
    elif kind == "later":
        out = find_later(ws)
    elif kind == "common":
        out = find_common(ws, views, strict=strict)
    else:
        raise AnalysisError("Choose what to find: earlier, later or common.")
    total = out.pop("total")
    return {
        "kind": kind,
        "incident": {"id": inc.id, "local_id": inc.local_id, "label": inc.label, "case": proceeding.code},
        "cases": [v.code for v in views] if kind == "common" else [proceeding.code],
        "mode": "strict" if strict else "union",
        **out,
        "results": out["results"][:MAX_ROWS],
        "truncated": total > MAX_ROWS,
    }
