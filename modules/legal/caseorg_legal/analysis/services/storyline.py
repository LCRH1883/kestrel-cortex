"""Storyline mode: lanes over time for one focal entity.

Focus kinds:

- ``party:<Party id>`` (the same id the timeline party lens takes): one lane per incident of the primary
  proceeding that the party's events belong to, plus "Not in an incident"; items are events where the party has a
  recorded role or gave a visible account.
- ``incident:<local id>`` (primary proceeding): one lane per participant (a recorded role or a visible account),
  plus "No recorded participant"; items are the member events.
- ``pattern:<local id>`` (primary proceeding): lanes candidate / reviewed / counterexample / context; items are the
  member events (an incident member contributes its core events).

Everything rests on the timeline: the same ``event:<id>`` item ids, the same placement (``timeline.placement``),
the same visibility (``chronology.services.event_payload`` with ``View``; ``strict`` keeps only what the primary may
see) and the same 404s. ``links`` are recorded event relations eligible in the requested cases (rejected ones left
out, as on the map); ``changes`` lists, in date order, how the focal entity's recorded relationships change, from
recorded rows only. Nothing here says why anything happened.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db.models import Q

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import EventRelation, EventRole
from caseorg_core.chronology.services import View, _events_qs, event_payload

from ..models import Incident, IncidentEvent, PatternHypothesis, PatternMember
from . import patterns as pattern_services
from . import timeline as tl
from .common import AnalysisError

MAX_ITEMS = tl.MAX_ITEMS
MAX_UNDATED = tl.MAX_CONTEXT
MAX_CHANGES = 200
FOCI = ("party", "incident", "pattern")
NOTICE = ("Lanes and links show recorded items in date order. They are not findings and do not say why anything "
          "happened; a shared lane or a recurring party is not a pattern of conduct.")
UNDATED = "Date unknown"
ROLE_LABELS = dict(EventRole.Role.choices)
REVIEW_LABELS = {k: v.lower() for k, v in EventRelation.ReviewStatus.choices}


def parse_focus(value: str | None) -> tuple[str, str]:
    kind, _, ident = (value or "").partition(":")
    if kind not in FOCI or not ident:
        raise AnalysisError("Choose a person, an incident or a pattern to follow.", 400)
    return kind, ident


def _payloads(qs, views: list[View], pv: View, strict: bool) -> dict[int, dict]:
    out = {}
    for event in qs:
        p = event_payload(event, views, pv, strict=strict)
        if p is not None:
            out[event.id] = p
    return out


def _incidents_of(primary: Proceeding, event_ids) -> dict[int, list[dict]]:
    """The primary proceeding's incidents per event, by local id (same rule as the timeline)."""
    rows = (
        IncidentEvent.objects.filter(incident__proceeding=primary, event_id__in=list(event_ids),
                                     event__links__proceeding=primary)
        .select_related("incident").distinct()
    )
    out: dict[int, list[dict]] = {}
    for m in rows:
        out.setdefault(m.event_id, []).append(
            {"local_id": m.incident.local_id, "label": m.incident.label, "role": m.role,
             "role_label": m.get_role_display()}
        )
    for v in out.values():
        v.sort(key=lambda r: tl._local_key(r["local_id"]))
    return out


def _participants(p: dict) -> list[tuple[int, str, list[str]]]:
    """(party id, name, role values or ["account"]) from the visible roles and accounts of one event payload."""
    found: dict[int, tuple[str, list[str]]] = {}
    for r in p["roles"]:
        name, roles = found.setdefault(r["party"]["id"], (r["party"]["name"], []))
        if r["role"] not in roles:
            roles.append(r["role"])
    for a in p["accounts"]:
        if a["party"] and a["party"]["id"] not in found:
            found[a["party"]["id"]] = (a["party"]["name"], ["account"])
    out = []
    for pid, (name, roles) in found.items():
        roles.sort(key=lambda r: tl.ROLE_ORDER.get(r, len(tl.ROLE_ORDER)))
        out.append((pid, name, roles))
    out.sort(key=lambda t: (tl.ROLE_ORDER.get(t[2][0], len(tl.ROLE_ORDER)), t[1].lower(), t[0]))
    return out


def _roles_text(roles: list[str]) -> str:
    if roles == ["account"]:
        return "gave an account"
    return ", ".join(ROLE_LABELS.get(r, r).lower() for r in roles)


def _item(p: dict, lane: str, role: str) -> tl.Entry:
    place = tl.placement(p)
    item = {
        "id": f"event:{p['id']}",
        "event_id": p["id"],
        "lane": lane,
        "label": tl._clip(p["description"]),
        "start": place["start"],
        "end": place["end"],
        "display": place["display"],
        "date_label": p["date_label"],
        "precision": p["precision"],
        "range_meaning": p["range_meaning"],
        "time": p["time"],
        "timezone": p["timezone"],
        "date_text": p["date_text"],
        "uncertain": place["uncertain"],
        "role": role,
        "disputed": p["disputed"],
        "cases": p["cases"],
    }
    return tl.Entry(item, place["_lo"], place["_hi"], p["time"] or "", tl.PRECISION_RANK[p["precision"]])


def _sort_key(e: tl.Entry):
    if e.lo is None:
        return (1, date.max, "", 9, e.item["event_id"])
    return (0, e.lo, e.time, e.prank, e.item["event_id"])


# ------------------------------------------------------------------ focus builders


class Focus:
    def __init__(self, kind: str, ident, label: str):
        self.kind, self.ident, self.label = kind, ident, label
        self.lanes: list[dict] = []
        self.placed: dict[int, tuple[str, str]] = {}  # event id -> (lane, role text)
        self.payloads: dict[int, dict] = {}
        self.meta: dict = {}


def _party_focus(primary, views, pv, strict, ident) -> Focus:
    if not ident.isdigit():
        raise tl.not_found()  # a malformed id is just an unknown one (as on the timeline)
    party: Party = tl._party_or_404(ident)
    ids = [v.proceeding.id for v in views]
    qs = (_events_qs().filter(links__proceeding_id__in=ids)
          .filter(Q(roles__party=party) | Q(accounts__party=party)).distinct())
    payloads = _payloads(qs, views, pv, strict)
    involved = {}
    for eid, p in payloads.items():
        g = tl._party_groups(party.id, p)
        if g is not None:
            involved[eid] = g[1] or ["account"]
    is_party = ProceedingParty.objects.filter(
        party=party, proceeding_id__in=[pv.proceeding.id] if strict else ids
    ).exists()
    if not involved and not is_party:
        raise tl.not_found()
    f = Focus("party", party.id, party.name)
    f.payloads = {eid: payloads[eid] for eid in involved}
    incs = _incidents_of(primary, involved)
    f.meta = {"party": party, "incidents": incs, "roles": involved}
    lanes: dict[str, str] = {}
    for eid, roles in involved.items():
        rows = incs.get(eid, [])
        lane = f"incident:{rows[0]['local_id']}" if rows else "none"
        for r in rows:
            lanes[f"incident:{r['local_id']}"] = f"{r['local_id']} · {r['label']}"
        f.placed[eid] = (lane, f"{party.name}: {_roles_text(roles)}")
    ordered = sorted((k for k in lanes), key=lambda k: tl._local_key(k[9:]))
    f.lanes = [{"id": k, "label": lanes[k]} for k in ordered]
    if any(lane == "none" for lane, _ in f.placed.values()):
        f.lanes.append({"id": "none", "label": "Not in an incident"})
    return f


def _incident_focus(primary, views, pv, strict, ident) -> Focus:
    inc = Incident.objects.filter(proceeding=primary, local_id=ident).first()
    if inc is None:
        raise tl.not_found()
    members = {
        m.event_id: m for m in IncidentEvent.objects.filter(incident=inc, event__links__proceeding=primary)
    }
    payloads = _payloads(_events_qs().filter(id__in=members), views, pv, strict)
    f = Focus("incident", inc.local_id, f"{inc.local_id} · {inc.label}")
    f.payloads = payloads
    names: dict[int, str] = {}
    parts: dict[int, list] = {}
    # Lanes in order of each participant's first appearance (date order, undated last).
    for eid, p in sorted(payloads.items(), key=lambda kv: _sort_key(_item(kv[1], "", ""))):
        people = _participants(p)
        parts[eid] = people
        for pid, name, _ in people:
            names[pid] = name
        lane = f"party:{people[0][0]}" if people else "none"
        who = "; ".join(f"{name}: {_roles_text(roles)}" for _, name, roles in people)
        role = members[eid].get_role_display() + (f" · {who}" if who else "")
        f.placed[eid] = (lane, role)
    f.meta = {"incident": inc, "participants": parts}
    f.lanes = [{"id": f"party:{pid}", "label": names[pid]} for pid in names]
    if any(lane == "none" for lane, _ in f.placed.values()):
        f.lanes.append({"id": "none", "label": "No recorded participant"})
    return f


def _pattern_focus(primary, views, pv, strict, ident) -> Focus:
    pattern = PatternHypothesis.objects.filter(proceeding=primary, local_id=ident).first()
    if pattern is None:
        raise tl.not_found()
    ctx = pattern_services.Context(primary, [pattern])
    members = sorted(ctx.members[pattern.id],
                     key=lambda m: (m.incident_id is not None, pattern_services.RELATION_ORDER[m.relation], m.id))
    f = Focus("pattern", pattern.local_id, f"{pattern.local_id} · {pattern.label}")
    for m in members:
        label = m.get_relation_display()
        if m.event_id:
            f.placed.setdefault(m.event_id, (m.relation, label))
        else:
            for e in ctx.events_of(m):
                f.placed.setdefault(e.id, (m.relation, f"{label} (core event of {m.incident.local_id})"))
    f.payloads = _payloads(_events_qs().filter(id__in=list(f.placed)), views, pv, strict)
    f.placed = {eid: v for eid, v in f.placed.items() if eid in f.payloads}
    f.lanes = [{"id": r, "label": label} for r, label in PatternMember.Relation.choices]
    f.meta = {"pattern": pattern}
    return f


# ------------------------------------------------------------------ changes


def _when(item: dict) -> str:
    return item["date_label"] if item["start"] is not None else UNDATED


def _party_changes(f: Focus, ordered: list[dict]) -> list[dict]:
    party = f.meta["party"]
    out: list[dict] = []
    seen_inc: set[str] = set()
    seen_with: set[int] = set()
    last_roles: list[str] | None = None
    for item in ordered:
        eid = item["event_id"]
        p = f.payloads[eid]
        incs = f.meta["incidents"].get(eid, [])
        when = _when(item)
        if not out:
            out.append({"date_label": when, "text": f"First recorded item for {party.name}: {item['label']}"})
        for r in incs:
            if r["local_id"] not in seen_inc:
                seen_inc.add(r["local_id"])
                out.append({"date_label": when,
                            "text": f"{party.name} first appears in {r['local_id']} · {r['label']} "
                                    f"({r['role_label'].lower()} event)"})
        suffix = f" ({incs[0]['local_id']})" if incs else ""
        for pid, name, _ in _participants(p):
            if pid != party.id and pid not in seen_with:
                seen_with.add(pid)
                out.append({"date_label": when, "text": f"{party.name} first appears with {name}{suffix}"})
        roles = f.meta["roles"][eid]
        if roles != ["account"]:
            if last_roles is not None and roles != last_roles:
                out.append({"date_label": when,
                            "text": f"{party.name}'s recorded role changes from {_roles_text(last_roles)} "
                                    f"to {_roles_text(roles)}"})
            last_roles = roles
    return out


def _incident_changes(f: Focus, ordered: list[dict]) -> list[dict]:
    inc = f.meta["incident"]
    out: list[dict] = []
    last: dict[int, list[str]] = {}
    for item in ordered:
        when = _when(item)
        for pid, name, roles in f.meta["participants"][item["event_id"]]:
            if pid not in last:
                out.append({"date_label": when,
                            "text": f"{name} first appears in {inc.local_id} ({_roles_text(roles)})"})
            elif roles != last[pid] and roles != ["account"] and last[pid] != ["account"]:
                out.append({"date_label": when,
                            "text": f"{name}'s recorded role in {inc.local_id} changes from "
                                    f"{_roles_text(last[pid])} to {_roles_text(roles)}"})
            if roles != ["account"] or pid not in last:
                last[pid] = roles
    return out


def _pattern_changes(f: Focus, ordered: list[dict]) -> list[dict]:
    out = []
    seen: set[str] = set()
    labels = dict(PatternMember.Relation.choices)
    for item in ordered:
        lane = item["lane"]
        head = f"First {labels[lane].lower()} recorded" if lane not in seen else labels[lane]
        seen.add(lane)
        out.append({"date_label": _when(item), "text": f"{head}: {item['label']}"})
    return out


# ------------------------------------------------------------------ build


def build(primary: Proceeding, others: list[Proceeding], *, focus: str, mode: str = "union",
          date_from: date | None = None, date_to: date | None = None) -> dict:
    kind, ident = parse_focus(focus)
    strict = mode == "strict"
    pv = View(primary)
    views = [pv] + [View(p) for p in others]
    builder = {"party": _party_focus, "incident": _incident_focus, "pattern": _pattern_focus}[kind]
    f = builder(primary, views, pv, strict, ident)

    entries = [_item(f.payloads[eid], lane, role) for eid, (lane, role) in f.placed.items()]
    window = date_from is not None or date_to is not None
    lo_w = date_from or date.min
    hi_w = (date_to + timedelta(days=1)) if date_to else date.max
    dated = [e for e in entries if e.lo is not None and (not window or (e.hi > lo_w and e.lo < hi_w))]
    undated = [e for e in entries if e.lo is None]
    dated.sort(key=_sort_key)
    undated.sort(key=_sort_key)
    truncated = len(dated) > MAX_ITEMS or len(undated) > MAX_UNDATED
    items = [e.item for e in dated[:MAX_ITEMS]]
    undated_items = [e.item for e in undated[:MAX_UNDATED]]

    present = {i["id"] for i in items}
    links, seen = [], set()
    for item in items:
        p = f.payloads[item["event_id"]]
        for rel in p["relations"]:
            other = f"event:{rel['other']['id']}"
            if rel["id"] in seen or other not in present or rel["review_status"] == "rejected":
                continue
            seen.add(rel["id"])
            a, b = (item["id"], other) if rel["direction"] == "out" else (other, item["id"])
            state = REVIEW_LABELS.get(rel["review_status"], rel["review_status"])
            if rel["dispute_state"] == EventRelation.DisputeState.DISPUTED:
                state += ", disputed"
            links.append({"id": f"rel:{rel['id']}", "from": a, "to": b, "kind": rel["kind"],
                          "label": f"{rel['kind_label']} ({state})", "cases": rel["visible_in"]})

    ordered = items + undated_items
    changes = {"party": _party_changes, "incident": _incident_changes, "pattern": _pattern_changes}[kind](f, ordered)

    # Lanes: the focus's lanes, in a fixed order; a lane whose items all sit in another lane says so.
    used = {i["lane"] for i in ordered}
    lanes = []
    for n, lane in enumerate(f.lanes, start=1):
        row = {"id": lane["id"], "label": lane["label"], "order": n}
        if lane["id"] not in used and kind != "pattern":
            row["note"] = "Its items are shown in another lane."
        lanes.append(row)

    return {
        "focus": {"kind": kind, "id": f.ident, "label": f.label},
        "cases": [v.code for v in views],
        "mode": "strict" if strict else "union",
        "lanes": lanes,
        "items": items,
        "links": links,
        "changes": changes[:MAX_CHANGES],
        "undated": undated_items,
        "truncated": truncated,
        "notice": NOTICE,
    }
