"""Incidents: named groups of events, as one proceeding's work product.

An incident is a grouping, not an assumed
wrong. Events are linked (IncidentEvent), never copied; one event may sit in
several incidents in different roles. An incident is visible only in its own
proceeding, and a membership only while its event is linked to that
proceeding. Nesting (parent) stays within the proceeding and may not loop.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from datetime import time as dtime

from django.db import IntegrityError, transaction
from django.db.models import Count, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount, Precision, RangeMeaning, format_date
from caseorg_core.chronology.services import PRECISION_RANK, View, _events_qs, event_payload, visible_events
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import TEXT_KINDS
from caseorg_core.transcripts import places

from ..models import Incident, IncidentEvent
from .common import AnalysisError, bump, check_revision, next_local_id

PREFIX = "INC-"


def incident_or_404(proceeding: Proceeding, local_id: str) -> Incident:
    incident = Incident.objects.select_related("parent").filter(proceeding=proceeding, local_id=local_id).first()
    if incident is None:
        raise AnalysisError("No such incident in this proceeding.", 404, "not_found")
    return incident


def _parent_in(proceeding: Proceeding, ref, *, child: Incident | None = None) -> Incident | None:
    """The parent incident by local_id ("INC-2") or id, in this proceeding, without creating a loop."""
    if ref in (None, ""):
        return None
    qs = Incident.objects.filter(proceeding=proceeding)
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        parent = qs.filter(id=int(ref)).first()
    else:
        parent = qs.filter(local_id=str(ref)).first()
    if parent is None:
        raise AnalysisError("That parent incident is not in this proceeding.")
    if child is not None:
        seen, node = set(), parent
        while node is not None and node.id not in seen:
            if node.id == child.id:
                raise AnalysisError("An incident cannot be nested inside itself or one of its own parts.")
            seen.add(node.id)
            node = node.parent
    return parent


def _member_count_qs(proceeding: Proceeding):
    return Incident.objects.filter(proceeding=proceeding).select_related("parent").annotate(
        member_count=Count(
            "memberships", filter=Q(memberships__event__links__proceeding=proceeding), distinct=True
        )
    )


# ------------------------------------------------------------------ incidents


def create_incident(*, proceeding: Proceeding, user, data: dict) -> Incident:
    label = (data.get("label") or "").strip()
    if not label:
        raise AnalysisError("Name the incident.")
    with transaction.atomic():
        parent = _parent_in(proceeding, data.get("parent"))
        # Lock the proceeding's incidents so two creates cannot take the same ID.
        existing = list(
            Incident.objects.select_for_update().filter(proceeding=proceeding).values_list("local_id", flat=True)
        )
        return Incident.objects.create(
            proceeding=proceeding, local_id=next_local_id(existing, PREFIX, proceeding=proceeding), label=label,
            summary=(data.get("summary") or "").strip(), parent=parent, created_by=user,
        )


def update_incident(*, incident: Incident, data: dict) -> Incident:
    with transaction.atomic():
        inc = Incident.objects.select_for_update().get(id=incident.id)
        check_revision(inc, data.get("revision"))
        if "label" in data:
            inc.label = (data["label"] or "").strip()
            if not inc.label:
                raise AnalysisError("Name the incident.")
        if "summary" in data:
            inc.summary = (data["summary"] or "").strip()
        if "parent" in data:
            inc.parent = _parent_in(inc.proceeding, data["parent"], child=inc)
        bump(inc)
        inc.save()
    return inc


def delete_incident(incident: Incident) -> None:
    with transaction.atomic():
        incident.delete()  # memberships cascade; children's parent becomes null


# ------------------------------------------------------------------ memberships


def _role(value) -> str:
    value = value or IncidentEvent.Role.CORE
    if value not in IncidentEvent.Role.values:
        raise AnalysisError("Choose the event's role in the incident.")
    return value


def add_member(*, incident: Incident, data: dict) -> IncidentEvent:
    event_id = data.get("event_id")
    event = visible_events(incident.proceeding).filter(id=event_id).first() if event_id else None
    if event is None:
        raise AnalysisError("No such event in this proceeding.", 404, "not_found")
    try:
        with transaction.atomic():
            return IncidentEvent.objects.create(
                incident=incident, event=event, role=_role(data.get("role")),
                note=(data.get("note") or "").strip(),
            )
    except IntegrityError as exc:
        raise AnalysisError("That event is already part of this incident.", 409, "duplicate") from exc


def member_or_404(incident: Incident, membership_id: int) -> IncidentEvent:
    member = (
        IncidentEvent.objects.select_related("event")
        .filter(id=membership_id, incident=incident, event__links__proceeding=incident.proceeding_id)
        .first()
    )
    if member is None:
        raise AnalysisError("No such event in this incident.", 404, "not_found")
    return member


def update_member(*, member: IncidentEvent, data: dict) -> IncidentEvent:
    if "role" in data:
        member.role = _role(data["role"])
    if "note" in data:
        member.note = (data["note"] or "").strip()
    with transaction.atomic():
        member.save()
    return member


def delete_member(member: IncidentEvent) -> None:
    with transaction.atomic():
        member.delete()


# ------------------------------------------------------------------ payloads


def _ref(inc: Incident | None) -> dict | None:
    return {"id": inc.id, "local_id": inc.local_id, "label": inc.label} if inc is not None else None


def member_payload(m: IncidentEvent) -> dict:
    e = m.event
    return {
        "id": m.id, "role": m.role, "role_label": m.get_role_display(), "note": m.note,
        "event": {"id": e.id, "description": e.description, "date_label": e.date_label, "precision": e.precision},
    }


def incident_summary(inc: Incident, member_count: int | None = None) -> dict:
    if member_count is None:
        member_count = getattr(inc, "member_count", None)
    if member_count is None:
        member_count = inc.memberships.filter(event__links__proceeding=inc.proceeding_id).count()
    return {
        "id": inc.id,
        "local_id": inc.local_id,
        "label": inc.label,
        "summary": inc.summary,
        "parent": _ref(inc.parent),
        "member_count": member_count,
        "revision": inc.revision,
    }


def incident_detail(inc: Incident) -> dict:
    members = list(
        IncidentEvent.objects.select_related("event")
        .filter(incident=inc, event__links__proceeding=inc.proceeding_id)
        .order_by("event__date_start", "event_id", "id")
    )
    out = incident_summary(inc, member_count=len(members))
    out["members"] = [member_payload(m) for m in members]
    out["children"] = [_ref(c) for c in inc.children.order_by("id")]
    ws = workspace(inc, members)
    out.update(
        span=ws.span(), sections=ws.sections(), participants=ws.participants(), issues=ws.issues(),
        sources=ws.sources(), relations=ws.relations(),
    )
    return out


# ------------------------------------------------------------------ workspace
#
# Everything below is computed from chronology.services.event_payload for the
# incident's own proceeding, so a row appears only where that proceeding may
# see it: accounts (and so parties and sources) only when their evidence is
# permitted here, relations only when both events and every source are.
# Dates are precision-honest: a month-only event sorts by the first day of its
# month but only ever shows "May 2024"; an unknown date is never placed.


def period_end(obj) -> date | None:
    """The last day an event's recorded date could refer to (end of the month/year; end of a range)."""
    if obj.precision == Precision.UNKNOWN or obj.date_start is None:
        return None
    end = obj.date_end or obj.date_start
    if obj.precision == Precision.MONTH:
        return end.replace(day=calendar.monthrange(end.year, end.month)[1])
    if obj.precision == Precision.YEAR:
        return end.replace(month=12, day=31)
    return end


def date_sort_key(obj, ident: int) -> tuple:
    """Chronological order on the recorded period's start; unknown dates last, never interleaved."""
    if obj.precision == Precision.UNKNOWN or obj.date_start is None:
        return (1, date.max, 9, dtime.max, ident)
    return (0, obj.date_start, PRECISION_RANK[obj.precision], obj.time or dtime.min, ident)


def is_uncertain(obj) -> bool:
    """Month/year precision or a 'between' bound: shown as a period, never as a day."""
    return obj.precision in (Precision.MONTH, Precision.YEAR) or bool(
        obj.date_end and obj.date_end != obj.date_start and obj.range_meaning == RangeMeaning.BETWEEN
    )


def event_brief(event: Event, payload: dict) -> dict:
    """The compact event row used by incident sections and finders."""
    return {
        "id": event.id,
        "description": event.description,
        "date_label": event.date_label,
        "precision": event.precision,
        "range_meaning": event.range_meaning,
        "time": event.time_label,
        "timezone": event.timezone,
        "date_text": event.date_text,
        "uncertain": is_uncertain(event),
        "cases": payload["cases"],
        "disputed": payload["disputed"],
        "account_count": payload["account_count"],
        "competing_count": payload["competing_count"],
    }


def account_anchor(acc: EventAccount):
    return acc.evidence_use.anchor if acc.evidence_use_id else acc.anchor


def pages_label(page_start, page_end) -> str:
    if page_start is None:
        return ""
    if page_end is None or page_end == page_start:
        return f"p. {page_start}"
    return f"pp. {page_start}\u2013{page_end}"


def source_place(src: dict) -> str:
    """"p. 5", "TR-0002 45:4", "messages 3–5"."""
    return src["where"].removeprefix("PDF ")


def source_label(src: dict) -> str:
    return f"{src['label']} {source_place(src)}".strip()


SECTION_KEYS = ("before", "during", "after", "competing", "undated")


@dataclass
class Workspace:
    """An incident's visible members, loaded in bulk, and the views built from them."""

    incident: Incident
    view: View
    members: list[IncidentEvent]
    events: dict[int, Event]
    payloads: dict[int, dict]

    def _core(self) -> list[Event]:
        return [
            self.events[m.event_id] for m in self.members
            if m.role == IncidentEvent.Role.CORE and self.events[m.event_id].precision != Precision.UNKNOWN
        ]

    def bounds(self) -> tuple[date | None, date | None]:
        """First core start and last core end (period end), or (None, None) without a dated core event."""
        core = self._core()
        if not core:
            return None, None
        return min(e.date_start for e in core), max(period_end(e) for e in core)

    def span(self) -> dict:
        return core_span(self._core())


    def section_of(self, m: IncidentEvent, first: date | None, last: date | None) -> str:
        e = self.events[m.event_id]
        R = IncidentEvent.Role
        if m.role == R.COMPETING:
            return "competing"
        if e.precision == Precision.UNKNOWN:
            return "undated"
        if m.role == R.CONTRIBUTING:
            return "before"
        if m.role == R.AFTERMATH:
            return "after"
        if m.role == R.CONTEXT and first is not None:
            if e.date_start < first:
                return "before"
            if e.date_start > last:
                return "after"
        return "during"

    def sections(self) -> dict:
        first, last = self.bounds()
        out = {k: [] for k in SECTION_KEYS}
        for m in sorted(self.members, key=lambda m: date_sort_key(self.events[m.event_id], m.event_id)):
            e = self.events[m.event_id]
            out[self.section_of(m, first, last)].append({
                "membership_id": m.id, "role": m.role, "role_label": m.get_role_display(), "note": m.note,
                "event": event_brief(e, self.payloads[e.id]),
            })
        return out

    def participants(self) -> list[dict]:
        seen: dict[int, dict] = {}

        def add(party: dict, label: str, event_id: int):
            row = seen.setdefault(party["id"], {"party": {"id": party["id"], "name": party["name"]},
                                                "roles": [], "events": []})
            if label not in row["roles"]:
                row["roles"].append(label)
            if event_id not in row["events"]:
                row["events"].append(event_id)

        for m in self.members:
            p = self.payloads[m.event_id]
            for r in p["roles"]:
                add(r["party"], r["role_label"], m.event_id)
            for a in p["accounts"]:
                if a["party"]:
                    add(a["party"], "Gave an account", m.event_id)
        return sorted(seen.values(), key=lambda r: (r["party"]["name"].lower(), r["party"]["id"]))

    def issues(self) -> list[dict]:
        rows: dict[str, dict] = {}
        for m in self.members:
            for cl in self.payloads[m.event_id]["claims"]:  # this proceeding's claims only (single view)
                row = rows.setdefault(cl["claim"], {"claim": cl["claim"], "title": cl["title"], "roles": [],
                                                    "events": []})
                if cl["role_label"] not in row["roles"]:
                    row["roles"].append(cl["role_label"])
                if m.event_id not in row["events"]:
                    row["events"].append(m.event_id)
        out = []
        for row in rows.values():
            row["role_label"] = ", ".join(row["roles"])
            out.append(row)
        return sorted(out, key=lambda r: _natural(r["claim"]))

    def anchors(self) -> dict[int, dict]:
        """anchor id -> source row, from accounts visible in this proceeding only."""
        rows: dict[int, dict] = {}
        for m in self.members:
            for a in self.payloads[m.event_id]["accounts"]:
                src = a["source"]
                if not src:
                    continue
                row = rows.get(src["anchor_id"])
                if row is None:
                    row = rows[src["anchor_id"]] = {
                        **{k: src[k] for k in ("anchor_id", "label", "version", "page_start", "page_end", "where", "quote")},
                        "events": [], "accounts": 0,
                    }
                row["accounts"] += 1
                if m.event_id not in row["events"]:
                    row["events"].append(m.event_id)
        return rows

    def sources(self) -> list[dict]:
        rows = self.anchors()
        words = places.words_of(list(Anchor.objects.filter(pk__in=rows, version__kind__in=TEXT_KINDS)
                                     .select_related("version")))
        for anchor_id, text in words.items():  # a transcript's lines, as a screen shows them
            rows[anchor_id]["words"] = text
        return sorted(rows.values(),
                      key=lambda r: (r["label"], r["page_start"] or 0, r["anchor_id"]))

    def relations(self) -> list[dict]:
        member_ids = {m.event_id for m in self.members}
        out: dict[int, dict] = {}
        for m in self.members:
            e = self.events[m.event_id]
            here = {"id": e.id, "description": e.description, "date_label": e.date_label}
            for r in self.payloads[m.event_id]["relations"]:
                if r["id"] in out:
                    continue
                ends = (here, r["other"]) if r["direction"] == "out" else (r["other"], here)
                row = {k: v for k, v in r.items() if k not in ("direction", "other")}
                row["from_event"] = {**ends[0], "member": ends[0]["id"] in member_ids}
                row["to_event"] = {**ends[1], "member": ends[1]["id"] in member_ids}
                row["between_members"] = row["from_event"]["member"] and row["to_event"]["member"]
                out[r["id"]] = row
        return [out[k] for k in sorted(out)]


def _natural(local_id: str) -> tuple:
    head = local_id.rstrip("0123456789")
    tail = local_id[len(head):]
    return (head, int(tail) if tail else 0, local_id)


def workspace(inc: Incident, members: list[IncidentEvent] | None = None) -> Workspace:
    """Load an incident's visible members and their chronology payloads in a fixed number of queries."""
    if members is None:
        members = list(
            IncidentEvent.objects.filter(incident=inc, event__links__proceeding=inc.proceeding_id).order_by("id")
        )
    view = View(inc.proceeding)
    events = {e.id: e for e in _events_qs().filter(id__in=[m.event_id for m in members])}
    payloads = {}
    for eid, e in events.items():
        payload = event_payload(e, [view], view)
        if payload is not None:
            payloads[eid] = payload
    members = [m for m in members if m.event_id in payloads]
    return Workspace(incident=inc, view=view, members=members, events=events, payloads=payloads)


def core_span(core: list[Event]) -> dict:
    """Date span of an incident's dated core events, precision-honest (never a made-up day)."""
    if not core:
        return {"start": None, "end": None, "date_label": "No dated core event", "uncertain": False,
                "core_count": 0}
    first = min(core, key=lambda e: date_sort_key(e, e.id))
    last = max(core, key=lambda e: (period_end(e), e.id))
    start, end = first.date_start, period_end(last)
    if first.id == last.id:
        label = first.date_label
    else:
        last_value = last.date_end or last.date_start
        label = f"{format_date(first.date_start, first.precision)} \u2013 {format_date(last_value, last.precision)}"
    return {
        "start": start, "end": end, "date_label": label,
        "start_precision": first.precision, "end_precision": last.precision,
        "uncertain": any(is_uncertain(e) for e in (first, last)), "core_count": len(core),
    }


def _list_spans(proceeding: Proceeding, incident_ids: list[int]) -> dict[int, dict]:
    """Spans for the incident list in two queries: dated core members whose event this proceeding may see."""
    by_incident: dict[int, list[int]] = {}
    for inc_id, ev_id in IncidentEvent.objects.filter(
        incident_id__in=incident_ids, role=IncidentEvent.Role.CORE, event__links__proceeding=proceeding,
    ).exclude(event__precision=Precision.UNKNOWN).values_list("incident_id", "event_id"):
        by_incident.setdefault(inc_id, []).append(ev_id)
    events = Event.objects.in_bulk({e for ids in by_incident.values() for e in ids})
    return {i: core_span([events[e] for e in by_incident.get(i, [])]) for i in incident_ids}


def list_incidents(proceeding: Proceeding) -> list[dict]:
    incidents = list(_member_count_qs(proceeding))
    spans = _list_spans(proceeding, [i.id for i in incidents])
    return [{**incident_summary(inc), "span": spans[inc.id]} for inc in incidents]


# ------------------------------------------------------------------ search


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Incidents are this proceeding's own work product; other proceedings never see them."""
    from caseorg_core.extraction.pdf import normalize_for_search

    tokens = normalized.split()
    if not tokens:
        return []
    hits = []
    for inc in Incident.objects.filter(proceeding=proceeding):
        text = normalize_for_search(" ".join((inc.local_id, inc.label, inc.summary)))
        if not all(t in text for t in tokens):
            continue
        hits.append({
            "kind": "incident",
            "id": inc.id,
            "title": f"{inc.local_id} · {inc.label[:120]}",
            "snippet": (inc.summary or inc.label)[:240],
            "url": f"/c/{proceeding.code}/analysis/map?root=incident:{inc.id}",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
