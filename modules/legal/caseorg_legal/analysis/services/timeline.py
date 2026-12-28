"""Timeline lenses.

One read-only projection of the chronology, placed on a time axis. Every
visibility decision is chronology's own (``chronology.services.View`` and
``event_payload``): an event, account or relation appears only where a viewed
proceeding may see it, ``strict`` keeps only what the primary proceeding may
see (chronology's ``mode=strict``; our ``union`` is its ``all``), and the
``truncated`` flag only ever counts rows that were visible.

Identity: an event is always ``event:<id>`` and carries the same date fields
in every lens. A later account (statement made after the event, or recorded as
a later account / corroboration) is its own ``account:<id>`` item placed by
the date the statement was made, linked to the event it describes.

Dates are never invented: month and year precision occupy the whole period
and are marked uncertain, a ``between`` range is an uncertainty bound (marked
uncertain), a time of day is shown only when recorded, and an unknown date has
no position at all (``context.undated``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology import date_compare
from caseorg_core.chronology.models import ClaimEvent, EventAccount, EventRole, Precision, RangeMeaning, format_date
from caseorg_core.chronology.services import PRECISION_RANK, View, _events_qs, event_payload

from ...people.models import CaseRole
from ..models import Incident, IncidentEvent
from .common import AnalysisError

MAX_ITEMS = 500
MAX_CONTEXT = 200
NOT_FOUND = "No such record in this proceeding."

LENSES = ("case", "claim", "incident", "cross", "party", "witness", "procedure", "documents")
DIMENSIONS = ("occurrence", "statement", "reported")
MODES = ("union", "strict")

LATER_GROUP = {"id": "later_accounts", "label": "Later accounts"}
LATER_RELATIONS = (EventAccount.Relation.LATER_ACCOUNT, EventAccount.Relation.CORROBORATING)

CLAIM_GROUPS = [
    (ClaimEvent.Role.CORE, "Core"),
    (ClaimEvent.Role.EARLIER_CONTEXT, "Earlier context"),
    (ClaimEvent.Role.LATER_CONTEXT, "Later context"),
]
INCIDENT_GROUPS = [
    ("before", "Before (contributing and earlier context)"),
    ("core", "During (core, and context within the core dates)"),
    ("after", "After (aftermath and later context)"),
    ("competing", "Competing accounts"),
]
ROLE_ORDER = {r: i for i, r in enumerate(EventRole.Role.values)}
INCIDENT_ROLE_ORDER = {r: i for i, r in enumerate(IncidentEvent.Role.values)}
_NUM = re.compile(r"(\d+)$")


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _clip(text: str, limit: int = 120) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _local_key(local_id: str) -> tuple[str, int, str]:
    m = _NUM.search(local_id or "")
    return (local_id[: m.start()] if m else local_id, int(m.group(1)) if m else 0, local_id)


def resolve_proceedings(code: str, compare: list[str]) -> tuple[Proceeding, list[Proceeding]]:
    """Primary and compared proceedings; any unknown code is the generic 404."""
    wanted = {code, *compare}
    found = {p.code: p for p in Proceeding.objects.filter(code__in=wanted)}
    if wanted - set(found):
        raise not_found()
    seen, others = {code}, []
    for c in compare:
        if c not in seen:  # the primary itself, or a repeat, is ignored
            seen.add(c)
            others.append(found[c])
    return found[code], others


# ------------------------------------------------------------------ placement


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def placement(obj: dict) -> dict:
    """Where a dated record sits on the axis. ``end`` is exclusive; unknown dates have no position.

    ``obj`` holds chronology's date fields (precision, date_start, date_end, range_meaning, time, timezone).
    """
    precision, start, end = obj["precision"], obj["date_start"], obj["date_end"]
    between = bool(end and end != start and obj["range_meaning"] == RangeMeaning.BETWEEN)
    if precision == Precision.UNKNOWN or start is None:
        return {"start": None, "end": None, "display": None, "uncertain": True,
                "_lo": None, "_hi": None}
    qualifier = obj.get("date_qualifier")
    if qualifier in ("before", "after", "about"):
        # Keep the boundary as source wording, not a dated point on the canvas.
        return {"start": None, "end": None, "display": None, "uncertain": True, "_lo": None, "_hi": None}
    last = end or start
    if precision == Precision.YEAR:
        lo, hi = date(start.year, 1, 1), date(last.year + 1, 1, 1)
        uncertain = True
    elif precision == Precision.MONTH:
        lo, hi = start.replace(day=1), _next_month(last)
        uncertain = True
    else:
        lo, hi = start, last + timedelta(days=1)
        uncertain = between
    is_point = precision == Precision.DAY and (end is None or end == start)
    if is_point:
        shown = f"{start.isoformat()}T{obj['time']}" if obj.get("time") else start.isoformat()
        return {"start": shown, "end": None, "display": "point", "uncertain": uncertain, "_lo": lo, "_hi": hi}
    return {"start": lo.isoformat(), "end": hi.isoformat(), "display": "range", "uncertain": uncertain,
            "_lo": lo, "_hi": hi}


def _statement_place(recorded_on: date | None) -> dict:
    if recorded_on is None:
        return {"start": None, "end": None, "display": None, "_lo": None, "_hi": None}
    return {"start": recorded_on.isoformat(), "end": None, "display": "point",
            "_lo": recorded_on, "_hi": recorded_on + timedelta(days=1)}


# ------------------------------------------------------------------ entries


@dataclass
class Entry:
    item: dict
    lo: date | None
    hi: date | None
    time: str = ""
    prank: int = 0
    linked: bool = False  # explicitly tied to the lens: kept as context outside the window
    related: set[str] = field(default_factory=set)  # item ids it is explicitly tied to (relations, accounts)

    @property
    def id(self) -> str:
        return self.item["id"]

    def sort_key(self):
        if self.lo is None:
            return (1, date.max, "", 9, self.item["type"] != "event", self.item["event_id"] or 0, self.id)
        return (0, self.lo, self.time, self.prank, self.item["type"] != "event", self.item["event_id"] or 0, self.id)


def _event_item(p: dict, group: str, incidents: list[dict], date_conflicts: set[int]) -> Entry:
    place = placement(p)
    item = {
        "id": f"event:{p['id']}",
        "type": "event",
        "event_id": p["id"],
        "account_id": None,
        "group": group,
        "label": _clip(p["description"]),
        "kind": p["kind"],
        "start": place["start"],
        "end": place["end"],
        "display": place["display"],
        "precision": p["precision"],
        "range_meaning": p["range_meaning"],
        "time": p["time"],
        "timezone": p["timezone"],
        "date_text": p["date_text"],
        "date_label": p["date_label"],
        "uncertain": place["uncertain"],
        "cases": p["cases"],
        "disputed": bool(p["competing_count"] or date_conflicts),
        "date_conflict_count": len(date_conflicts),
        "competing_count": p["competing_count"],
        "account_count": p["account_count"],
        "incidents": incidents,
        "describes": None,
    }
    return Entry(item, place["_lo"], place["_hi"], p["time"] or "", PRECISION_RANK[p["precision"]])


def _account_label(acc: dict, event: dict) -> str:
    who = acc["party"]["name"] if acc["party"] else (acc["source_text"] or "")
    head = f"{acc['relation_label']}" + (f" ({who})" if who else "")
    return _clip(f"{head}: {event['description']}")


def _account_item(acc: dict, event: dict, group: str, date_conflicts: set[int]) -> Entry:
    """An account placed by the date the statement was made, with the date it describes alongside."""
    place = _statement_place(acc["recorded_on"])
    rec = acc["recorded_on"]
    item = {
        "id": f"account:{acc['id']}",
        "type": "account",
        "event_id": event["id"],
        "account_id": acc["id"],
        "group": group,
        "label": _account_label(acc, event),
        "relation": acc["relation"],
        "relation_label": acc["relation_label"],
        "party": acc["party"],
        "source": acc["source"],
        "start": place["start"],
        "end": None,
        "display": place["display"],
        # The item's own placement is the statement date: a day, never a time.
        "precision": Precision.DAY if rec else Precision.UNKNOWN,
        "range_meaning": RangeMeaning.LASTED,
        "time": None,
        "timezone": "",
        "date_text": "",
        "date_label": format_date(rec, Precision.DAY) if rec else "Date of statement unknown",
        "uncertain": rec is None,
        "recorded_on": rec.isoformat() if rec else None,
        # The date this account gives for the event, as the source gives it.
        "account_date": {
            k: acc[k] for k in ("precision", "range_meaning", "time", "timezone", "date_text", "date_label")
        },
        "differs_from_event": acc["differs_from_event"],
        "cases": acc["visible_in"],
        "date_conflict": acc["id"] in date_conflicts,
        "event_disputed": bool(event["competing_count"] or date_conflicts),
        "disputed": acc["relation"] == EventAccount.Relation.COMPETING or acc["id"] in date_conflicts,
        "competing_count": int(acc["relation"] == EventAccount.Relation.COMPETING),
        "account_count": 0,
        "describes": {"event_id": event["id"], "date_label": event["date_label"]},
    }
    entry = Entry(item, place["_lo"], place["_hi"], "", 0)
    entry.related.add(f"event:{event['id']}")
    return entry


def _reported_item(acc: dict, event: dict, group: str, date_conflicts: set[int]) -> Entry:
    """Place the account by its own occurrence interval, retaining its statement date."""
    entry = _account_item(acc, event, group, date_conflicts)
    place = placement(acc)
    entry.item.update(entry.item["account_date"])
    entry.item.update({key: place[key] for key in ("start", "end", "display", "uncertain")})
    entry.lo, entry.hi = place["_lo"], place["_hi"]
    entry.time, entry.prank = acc["time"] or "", PRECISION_RANK[acc["precision"]]
    return entry


def _is_later(acc: dict, event_hi: date | None) -> bool:
    if acc["relation"] in LATER_RELATIONS:
        return True
    rec = acc["recorded_on"]
    return rec is not None and event_hi is not None and rec >= event_hi


# ------------------------------------------------------------------ lens


@dataclass
class Lens:
    name: str
    groups: list[dict]
    subject: dict | None = None
    # event id -> (group id, role, role label) for lenses that group by a recorded role
    roles: dict[int, tuple[str, str | None, str | None]] = field(default_factory=dict)
    event_ids: set[int] | None = None  # None: every visible event
    all_linked: bool = False


def _claim_lens(primary: Proceeding, local_id: str | None) -> Lens:
    if not local_id:
        raise AnalysisError("Choose an allegation for this timeline.", 400)
    claim = ClaimIssue.objects.filter(proceeding=primary, local_id=local_id).first()
    if claim is None:
        raise not_found()
    labels = dict(CLAIM_GROUPS)
    roles = {
        cl.event_id: (cl.role, cl.role, labels.get(cl.role, cl.role))
        for cl in ClaimEvent.objects.filter(claim=claim)
    }
    return Lens(
        "claim", [{"id": g, "label": label} for g, label in CLAIM_GROUPS],
        subject={"type": "claim", "local_id": claim.local_id, "title": claim.title},
        roles=roles, event_ids=set(roles), all_linked=True,
    )


def _incident_lens(primary: Proceeding, local_id: str | None) -> tuple[Lens, list[IncidentEvent]]:
    if not local_id:
        raise AnalysisError("Choose an incident for this timeline.", 400)
    inc = Incident.objects.filter(proceeding=primary, local_id=local_id).first()
    if inc is None:
        raise not_found()
    # A membership counts only while its event is linked to the incident's own proceeding.
    members = list(
        IncidentEvent.objects.filter(incident=inc, event__links__proceeding=primary).select_related("event")
    )
    lens = Lens(
        "incident", [{"id": g, "label": label} for g, label in INCIDENT_GROUPS],
        subject={"type": "incident", "local_id": inc.local_id, "label": inc.label},
        event_ids={m.event_id for m in members}, all_linked=True,
    )
    return lens, members


def _incident_roles(members: list[IncidentEvent], payloads: dict[int, dict]) -> dict:
    """Group incident members: before / during (core) / after / competing.

    Context members fall before, during or after by comparison with the core dates
    (by the start of the period each covers; nothing is inferred from order). Same
    rule as the incident workspace's sections."""
    core = [
        placement(payloads[m.event_id]) for m in members
        if m.role == IncidentEvent.Role.CORE and m.event_id in payloads
    ]
    core = [c for c in core if c["_lo"] is not None]
    first_core = min(c["_lo"] for c in core) if core else None
    # Exclusive end of the last core period; same rule as the incident workspace (incidents.Workspace.section_of).
    last_core_hi = max(c["_hi"] for c in core) if core else None
    out = {}
    for m in members:
        if m.event_id not in payloads:
            continue
        role = m.role
        if role == IncidentEvent.Role.CORE:
            group = "core"
        elif role == IncidentEvent.Role.CONTRIBUTING:
            group = "before"
        elif role == IncidentEvent.Role.AFTERMATH:
            group = "after"
        elif role == IncidentEvent.Role.COMPETING:
            group = "competing"
        else:
            lo = placement(payloads[m.event_id])["_lo"]
            if lo is None or first_core is None:
                group = "core"  # undated context is listed under context.undated; no core date to compare with
            elif lo < first_core:
                group = "before"
            elif lo >= last_core_hi:
                group = "after"
            else:
                group = "core"
        out[m.event_id] = (group, role, m.get_role_display())
    return out


def _party_or_404(party_id) -> Party:
    try:
        pid = int(party_id)
    except (TypeError, ValueError):
        raise AnalysisError("Choose a person or organization for this timeline.", 400) from None
    party = Party.objects.filter(id=kept_id(pid)).first()
    if party is None:
        raise not_found()
    return party


def _party_groups(party_id: int, payload: dict) -> tuple[str, list[str]] | None:
    roles = sorted({r["role"] for r in payload["roles"] if r["party"]["id"] == party_id}, key=ROLE_ORDER.get)
    if roles:
        return f"role:{roles[0]}", roles
    if any(a["party"] and a["party"]["id"] == party_id for a in payload["accounts"]):
        return "role:account", []
    return None


# ------------------------------------------------------------------ build


def build(
    primary: Proceeding, others: list[Proceeding], *, lens: str = "case", mode: str = "union",
    dimension: str = "occurrence", claim: str | None = None, incident: str | None = None,
    party: str | int | None = None, date_from: date | None = None, date_to: date | None = None,
) -> dict:
    strict = mode == "strict"
    pv = View(primary)
    views = [pv] + [View(p) for p in others]
    codes = [v.code for v in views]

    members: list[IncidentEvent] = []
    party_obj: Party | None = None
    if lens == "claim":
        spec = _claim_lens(primary, claim)
    elif lens == "incident":
        spec, members = _incident_lens(primary, incident)
    elif lens == "cross":
        if not others:
            raise AnalysisError("Choose at least one other case to compare.", 400)
        spec = Lens("cross", [{"id": "shared", "label": "Shared"}] +
                    [{"id": f"case:{c}", "label": f"{c} only"} for c in codes])
    elif lens == "party":
        party_obj = _party_or_404(party)
        spec = Lens("party", [], subject={"type": "party", "id": party_obj.id, "name": party_obj.name},
                    all_linked=True)
    elif lens == "witness":
        spec = Lens(lens, [{"id": "witness", "label": "Witnesses"}], all_linked=True)
    elif lens == "procedure":
        spec = Lens(lens, [{"id": "procedure", "label": "Court procedure"}], event_ids=set())
    elif lens == "documents":
        spec = Lens(lens, [{"id": "documents", "label": "Court documents"},
                           {"id": "letters", "label": "Correspondence"}], event_ids=set())
    else:
        spec = Lens("case", [])

    qs = _events_qs().filter(links__proceeding_id__in=[v.proceeding.id for v in views]).distinct()
    if spec.event_ids is not None:
        qs = qs.filter(id__in=spec.event_ids)
    payloads: dict[int, dict] = {}
    for event in qs:
        p = event_payload(event, views, pv, strict=strict)
        if p is not None:
            payloads[event.id] = p

    # Primary proceeding's incidents, for grouping (case lens) and the item's incident list.
    memberships = (
        IncidentEvent.objects.filter(incident__proceeding=primary, event_id__in=payloads.keys(),
                                     event__links__proceeding=primary)
        .select_related("incident").distinct()
    )
    incidents_of: dict[int, list[dict]] = {}
    for m in memberships:
        incidents_of.setdefault(m.event_id, []).append(
            {"local_id": m.incident.local_id, "label": m.incident.label, "role": m.role,
             "role_label": m.get_role_display()}
        )
    for rows in incidents_of.values():
        rows.sort(key=lambda r: _local_key(r["local_id"]))

    if lens == "incident":
        spec.roles = _incident_roles(members, payloads)
    elif lens == "party":
        involved = {}
        for eid, p in payloads.items():
            g = _party_groups(party_obj.id, p)
            if g is not None:
                involved[eid] = g
        is_party = in_case(party_obj, [pv.proceeding.id] if strict else [v.proceeding.id for v in views])
        if not involved and not is_party:
            raise not_found()  # a person the scope has no visible record of
        labels = dict(EventRole.Role.choices)
        used = sorted({g for g, _ in involved.values()},
                      key=lambda g: ROLE_ORDER.get(g.split(":", 1)[1], len(ROLE_ORDER)))
        spec.groups = [{"id": g, "label": labels.get(g.split(":", 1)[1], "Gave an account")} for g in used]
        spec.roles = {eid: (g, roles[0] if roles else "account", ", ".join(labels[r] for r in roles) or
                            "Gave an account") for eid, (g, roles) in involved.items()}

    witness_accounts = {}
    if lens == "witness":
        view_ids = [primary.id] if strict else [v.proceeding.id for v in views]
        witness_ids = set(CaseRole.objects.filter(proceeding_id__in=view_ids, role=CaseRole.Role.WITNESS)
                          .values_list("party_id", flat=True))
        witness_ids.update(ProceedingParty.objects.filter(
            proceeding_id__in=view_ids, role=ProceedingParty.Role.WITNESS,
        ).values_list("party_id", flat=True))
        for eid, p in payloads.items():
            witnesses = {r["party"]["id"] for r in p["roles"] if r["role"] == EventRole.Role.WITNESS}
            eligible = witness_ids | witnesses
            witness_accounts[eid] = [a for a in p["accounts"] if a["party"] and a["party"]["id"] in eligible]
            if witnesses or witness_accounts[eid]:
                spec.roles[eid] = ("witness", None, None)

    restricted = lens in ("claim", "incident", "party", "witness")

    def group_of(eid: int, p: dict) -> str:
        if restricted:
            return spec.roles[eid][0]
        if lens == "cross":
            return "shared" if len(p["cases"]) >= 2 else f"case:{p['cases'][0]}"
        incs = incidents_of.get(eid)
        return f"incident:{incs[0]['local_id']}" if incs else "none"

    entries: list[Entry] = []
    event_entries: dict[int, Entry] = {}
    for eid, p in payloads.items():
        if restricted and eid not in spec.roles:
            continue  # not part of this lens (e.g. party with no visible involvement)
        group = group_of(eid, p)
        date_conflicts = date_compare.conflicting(p, p["accounts"])
        accounts = witness_accounts[eid] if lens == "witness" else p["accounts"]
        if dimension in ("statement", "reported"):
            make_item = _reported_item if dimension == "reported" else _account_item
            for acc in accounts:
                e = make_item(acc, p, group, date_conflicts)
                e.linked = spec.all_linked
                entries.append(e)
            event_entries[eid] = _event_item(p, group, incidents_of.get(eid, []), date_conflicts)  # for window checks only
            continue
        ev = _event_item(p, group, incidents_of.get(eid, []), date_conflicts)
        ev.linked = spec.all_linked
        if eid in spec.roles:
            ev.item["role"], ev.item["role_label"] = spec.roles[eid][1], spec.roles[eid][2]
        if lens == "party":
            ev.item["party_roles"] = [
                {"role": r["role"], "role_label": r["role_label"]}
                for r in p["roles"] if r["party"]["id"] == party_obj.id
            ]
        event_entries[eid] = ev
        entries.append(ev)
        for acc in accounts:
            if _is_later(acc, ev.hi):
                a = _account_item(acc, p, LATER_GROUP["id"], date_conflicts)
                a.linked = True
                ev.related.add(a.id)
                entries.append(a)
        for rel in p["relations"]:
            ev.related.add(f"event:{rel['other']['id']}")

    if lens in ("procedure", "documents"):
        from .timeline_records import record_rows

        for proceeding in ([primary] if strict else [primary, *others]):
            for row in record_rows(proceeding, lens):
                day = row["day"]
                time = row.get("time") if day else None
                precision = Precision.DAY if day else Precision.UNKNOWN
                place = placement({"precision": precision, "date_start": day, "date_end": None,
                                   "range_meaning": "", "time": time})
                item = {
                    "id": row["id"], "type": "record", "event_id": None, "account_id": None,
                    "group": row["group"], "label": _clip(row["label"]), "href": row["href"],
                    "role_label": row["status"], "cases": [proceeding.code], "precision": precision,
                    "date_label": " ".join(filter(None, (format_date(day, precision), time))),
                    "date_text": "", "time": time,
                    "timezone": row.get("timezone", "") if time else "", "range_meaning": "",
                    "uncertain": place["uncertain"] or row.get("uncertain", False),
                    "disputed": False, "competing_count": 0, "account_count": 0, "describes": None,
                    **{k: place[k] for k in ("start", "end", "display")},
                }
                entries.append(Entry(item, place["_lo"], place["_hi"], time or "", PRECISION_RANK[precision]))

    # ---- window: in / earlier / later; explicit ties to the lens survive as context
    window = date_from is not None or date_to is not None
    lo_w = date_from or date.min
    hi_w = (date_to + timedelta(days=1)) if date_to and date_to < date.max else date.max

    def where(e: Entry) -> str:
        if e.lo is None:
            return "undated"
        if not window:
            return "in"
        if e.hi <= lo_w:
            return "earlier"
        if e.lo >= hi_w:
            return "later"
        return "in"

    place = {e.id: where(e) for e in entries}
    if dimension == "statement" and window:
        # A statement made outside the window about an event inside it stays as context.
        for e in entries:
            ev = event_entries.get(e.item["event_id"])
            if ev is not None and where(ev) == "in":
                e.linked = True
    in_window = {i for i, w in place.items() if w == "in"}
    for e in entries:
        if not e.linked and place[e.id] in ("earlier", "later") and e.related & in_window:
            e.linked = True  # a relation or account tying it to an in-window item
    # An in-window account's event outside the window: the account ties it in.
    for e in entries:
        if e.item["type"] == "account" and place[e.id] == "in":
            ev = event_entries.get(e.item["event_id"])
            if ev is not None:
                ev.linked = True

    buckets: dict[str, list[Entry]] = {"in": [], "earlier": [], "later": [], "undated": []}
    for e in entries:
        w = place[e.id]
        if w in ("earlier", "later") and not e.linked:
            continue
        buckets[w].append(e)
    truncated = False
    out: dict[str, list[dict]] = {}
    for name, cap in (("in", MAX_ITEMS), ("earlier", MAX_CONTEXT), ("later", MAX_CONTEXT), ("undated", MAX_CONTEXT)):
        rows = sorted(buckets[name], key=Entry.sort_key)
        if len(rows) > cap:
            truncated = True
            rows = rows[:cap]
        out[name] = [e.item for e in rows]

    present = {i["id"] for rows in out.values() for i in rows}
    links = []
    cited_order_links = []
    if dimension == "occurrence":
        seen_rel: set[int] = set()
        for eid, p in payloads.items():
            src = f"event:{eid}"
            if src not in present:
                continue
            for acc in p["accounts"]:
                aid = f"account:{acc['id']}"
                if aid in present:
                    when = format_date(acc["recorded_on"], Precision.DAY) if acc["recorded_on"] else "date unknown"
                    links.append({"from": src, "to": aid, "kind": "later_account", "relation": acc["relation"],
                                  "label": f"{acc['relation_label']} ({when})"})
            for rel in p["relations"]:
                if rel["id"] in seen_rel:
                    continue
                other = f"event:{rel['other']['id']}"
                if other not in present:
                    continue
                seen_rel.add(rel["id"])
                a, b = (src, other) if rel["direction"] == "out" else (other, src)
                links.append({"from": a, "to": b, "kind": "relation", "relation_id": rel["id"],
                              "relation_kind": rel["kind"], "label": rel["kind_label"],
                              "review_status": rel["review_status"], "dispute_state": rel["dispute_state"],
                              "cases": rel["visible_in"]})
                if primary.code in rel["visible_in"] and any(source["direction"] == "supports" for source in rel["sources"]):
                    cited_order_links.append(links[-1])

    from .timeline_language import projected_order

    order = projected_order(cited_order_links)
    # ---- groups: the lens's fixed groups, plus any group an item uses
    used = {i["group"] for rows in out.values() for i in rows}
    groups = list(spec.groups)
    if lens == "case":
        inc_groups = sorted({g for g in used if g.startswith("incident:")}, key=lambda g: _local_key(g[9:]))
        labels = {f"incident:{r['local_id']}": f"{r['local_id']} · {r['label']}"
                  for rows in incidents_of.values() for r in rows}
        groups = [{"id": g, "label": labels[g]} for g in inc_groups]
        if "none" in used:
            groups.append({"id": "none", "label": "Not in an incident"})
    if LATER_GROUP["id"] in used:
        groups.append(dict(LATER_GROUP))
    for n, g in enumerate(groups, start=1):
        g["order"] = n

    return {
        "lens": lens,
        "dimension": dimension,
        "cases": codes,
        "mode": "strict" if strict else "union",
        "subject": spec.subject,
        "window": {"from": date_from.isoformat() if date_from else None,
                   "to": date_to.isoformat() if date_to else None},
        "groups": groups,
        "items": out["in"],
        "links": links,
        "order": order,
        "context": {"earlier": out["earlier"], "later": out["later"], "undated": out["undated"]},
        "truncated": truncated,
    }


def in_case(party: Party, proceeding_ids: list[int]) -> bool:
    """Whether the person is a party to the claim or has a case role (a witness, say) in one of these cases."""
    return (ProceedingParty.objects.filter(party=party, proceeding_id__in=proceeding_ids).exists()
            or CaseRole.objects.filter(party=party, proceeding_id__in=proceeding_ids).exists())
