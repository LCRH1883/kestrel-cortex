"""Frozen, audience-cleared analysis snapshots.

``build(proceeding, user, request)`` returns ``(data, omitted_count)``: ``data`` is ``SnapshotData`` in
``web/src/features/analysis/exports/types.ts``, i.e. exactly what the export files may carry, and
``omitted_count`` is for the app only.

Order of work (nothing from the client is trusted):

1. ``resolve_scope`` re-checks the scope (claim / incident / argument / saved view) in this proceeding at freeze
   time; anything unknown, foreign or hidden is the generic 404.
2. The rows come from the EXISTING read services, always in ``strict`` mode (only what this proceeding may see):
   ``timeline.build`` (chronology), ``issue_matrix.issue_matrix`` (matrix), ``projection.build`` (relationship),
   ``reasoning_flags.load`` + ``proof._resolve`` (proof and worksheet), ``metrics.key_events`` (key events).
3. ``Gate``: every source a row rests on must pass ``review.policy.decide(..., destination=EXPORT_PRIVATE or
   EXPORT_SHARED)`` on top of the proceeding's own visibility. A record resting on ANY source that fails is left
   out entirely, and so is every record that relies on it (derived reasoning inherits restrictions).
4. For ``shareable`` the private work product is left out as well: gaps, review prompts, key-event reviews,
   notes and explanations on uses / memberships / roles, saved-view names.
5. Sources are numbered S1… in first-use order with paper locations from the chosen FROZEN binder edition only;
   graph nodes N1…, register rows R1…, chronology rows 1… are numbered after filtering, so nothing in ``data``
   betrays a left-out row.

Nothing here is evidence, an exhibit designation or a finding; node ids are never exhibit labels.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Any

from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventRelation, Precision
from caseorg_core.chronology.services import View
from caseorg_core.review import policy

from ..models import ElementProposition, GraphSnapshot, GraphView, Incident, InferenceStep
from .common import AnalysisError

FORMAT = "case-organizer.analysis-snapshot/1"
NOT_FOUND = "No such record in this proceeding."
QUOTE_LIMIT = 600
DIAGRAM_MAX_NODES = 25
PRIVATE_ONLY = ("key_events", "worksheet")

SCOPES = {
    "chronology": ("case", "claim", "incident"),
    "matrix": ("case", "claim"),
    "relationship": ("case", "claim", "incident", "view"),
    "proof": ("case", "claim", "argument", "view"),
    "key_events": ("case", "claim", "incident"),
    "worksheet": ("case", "claim", "argument"),
}

NOTICE = {
    "private": "Prepared from the private working analysis for the user's own preparation. "
               "Not evidence, not an exhibit designation and not a finding.",
    "shareable": "Prepared from the working analysis for the court and the parties. "
                 "Not evidence, not an exhibit designation and not a finding.",
}

PRECISION_TEXT = {
    Precision.DAY: "Day",
    Precision.MONTH: "Month only",
    Precision.YEAR: "Year only",
    Precision.UNKNOWN: "Date unknown",
}

_NUM = re.compile(r"(\d+)$")


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _natural(local_id: str) -> tuple:
    m = _NUM.search(local_id or "")
    return (local_id[: m.start()] if m else local_id, int(m.group(1)) if m else 0, local_id or "")


def canonical(obj: Any) -> bytes:
    """Canonical JSON bytes: sorted keys, no spaces, UTF-8."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edition_label(edition) -> str:
    return f"{edition.binder.title}, edition {edition.number}"


# ------------------------------------------------------------------ scope


@dataclass
class Scope:
    kind: str
    id: Any
    obj: Any
    description: str


def resolve_scope(proceeding: Proceeding, user, kind: str, scope: dict, *, audience: str = "private") -> Scope:
    """The request's scope re-checked in this proceeding. Wrong shape: 400; unknown, foreign or hidden: 404."""
    if not isinstance(scope, dict):
        raise AnalysisError("Choose what the export covers.")
    skind = scope.get("kind")
    if skind not in SCOPES.get(kind, ()):
        raise AnalysisError("That scope is not available for this kind of export.")
    value = scope.get("id")
    if skind == "case":
        return Scope("case", None, None, f"Whole case: {proceeding.code} {proceeding.title}".strip())
    if value in (None, ""):
        raise AnalysisError("Choose the record the export covers.")
    if skind == "claim":
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=str(value)).first()
        if claim is None:
            raise not_found()
        return Scope("claim", claim.local_id, claim, f"Allegation {claim.local_id}: {claim.title}")
    if skind == "incident":
        inc = Incident.objects.filter(proceeding=proceeding, local_id=str(value)).first()
        if inc is None:
            raise not_found()
        return Scope("incident", inc.local_id, inc, f"Incident {inc.local_id}: {inc.label}")
    if skind == "argument":
        from caseorg_legal.arguments.models import Argument

        try:
            arg_id = int(value)
        except (TypeError, ValueError):
            raise not_found() from None
        arg = Argument.objects.select_related("claim").filter(id=arg_id, proceeding=proceeding).first()
        if arg is None:
            raise not_found()
        return Scope("argument", arg.id, arg, f"Argument on {arg.claim.local_id}: {arg.title}")
    # saved view: the user's own view in this proceeding, of the matching kind
    try:
        view_id = int(value)
    except (TypeError, ValueError):
        raise not_found() from None
    view = GraphView.objects.filter(id=view_id, owner_id=getattr(user, "id", None), proceeding=proceeding).first()
    wanted = GraphView.Kind.PROOF if kind == "proof" else GraphView.Kind.RELATIONSHIP
    if view is None or view.kind != wanted:
        raise not_found()
    # A view's name is the user's own working label: private only.
    desc = f"Saved view: {view.name}" if audience == "private" else "Selected view of the case"
    return Scope("view", view.id, view, desc)


def parse_date(value, label: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise AnalysisError(f"Enter the {label} date as YYYY-MM-DD.") from None


# ------------------------------------------------------------------ gate and registers


class Gate:
    """Source clearance for one audience, decided now (never cached across requests)."""

    def __init__(self, proceeding: Proceeding, user, audience: str):
        self.proceeding = proceeding
        self.user = user
        self.audience = audience
        self.shareable = audience == "shareable"
        self.destination = policy.EXPORT_SHARED if self.shareable else policy.EXPORT_PRIVATE
        self.view = View(proceeding)
        self.sc = self.view.sc
        self._versions: dict[int, bool] = {}

    def version_ok(self, version) -> bool:
        if version is None:
            return False
        if version.id not in self._versions:
            self._versions[version.id] = self.sc.version_visible(version) and policy.decide(
                self.user, self.proceeding, version=version, destination=self.destination
            ).allowed
        return self._versions[version.id]

    def anchor_ok(self, anchor) -> bool:
        # A passage over chat messages marked not for court stays out of a shareable export, like a privileged item.
        return (anchor is not None and self.version_ok(anchor.version)
                and not policy.anchor_blocked(anchor, self.destination))

    def source_ok(self, use=None, anchor=None) -> bool:
        """Every given source passes (use: still a permitted use here AND its passage cleared)."""
        if use is not None and not (self.sc.use_visible(use) and self.anchor_ok(use.anchor)):
            return False
        if anchor is not None and not self.anchor_ok(anchor):
            return False
        return True


def _anchor_of(rec):
    """The passage a record (account, relation source, reasoning source) cites."""
    use = getattr(rec, "evidence_use", None)
    if use is not None:
        return use.anchor
    return getattr(rec, "anchor", None)


class Ctx:
    """Shared state for one build: gate, source and authority registers, records, omitted count."""

    def __init__(self, proceeding: Proceeding, user, audience: str, edition, scope: Scope,
                 date_from: date | None, date_to: date | None):
        self.proceeding = proceeding
        self.user = user
        self.audience = audience
        self.private = audience == "private"
        self.gate = Gate(proceeding, user, audience)
        self.edition = edition
        self.edition_label = edition_label(edition) if edition is not None else ""
        self.scope = scope
        self.date_from = date_from
        self.date_to = date_to
        self.sources: list[dict] = []
        self._source_refs: dict[int, str] = {}
        self.authorities: list[dict] = []
        self._authority_refs: dict[tuple, str] = {}
        self.records: set[tuple[str, int, int | None]] = set()
        self._omitted: set[tuple[str, int]] = set()
        self._aliases: dict[int, list[str]] | None = None

    # ---- bookkeeping
    def record(self, kind: str, obj) -> None:
        self.records.add((kind, obj.id, getattr(obj, "revision", None)))

    def omit(self, kind: str, obj_id: int) -> None:
        self._omitted.add((kind, obj_id))

    @property
    def omitted_count(self) -> int:
        return len(self._omitted)

    # ---- sources
    def _case_labels(self, item) -> list[str]:
        if self._aliases is None:
            from caseorg_legal.binders.models import CaseAlias

            self._aliases = defaultdict(list)
            for item_id, label in (
                CaseAlias.objects.filter(proceeding=self.proceeding).order_by("label", "id")
                .values_list("evidence_item_id", "label")
            ):
                self._aliases[item_id].append(label)
        # Only labels of items visible here (binders.services.aliases_for applies the same rule).
        return list(self._aliases.get(item.id, [])) if self.gate.sc.item_visible(item.id) else []

    def _paper(self, anchor) -> tuple[list[dict], bool]:
        if self.edition is None:
            return [], False
        from caseorg_legal.binders.services import placements_for

        rows = [r for r in placements_for(self.proceeding, anchor.version, anchor.page_start)
                if r["edition_id"] == self.edition.id]
        rows.sort(key=lambda r: (r["volume"], r["leaf"]))
        out, seen = [], set()
        for r in rows:
            key = (r["volume"], r["tab"], r["leaf"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"edition": self.edition_label, "volume": str(r["volume"]), "tab": r["tab"] or "",
                        "leaf": str(r["leaf"])})
        if anchor.page_start is None:
            out = out[:1]
        return out, not out

    def source_ref(self, anchor) -> str:
        """``S<n>`` for a cleared passage, registering it on first use."""
        if anchor.id in self._source_refs:
            return self._source_refs[anchor.id]
        ref = f"S{len(self.sources) + 1}"
        self._source_refs[anchor.id] = ref
        version = anchor.version
        item = version.evidence_item
        paper, missing = self._paper(anchor)
        self.sources.append({
            "ref": ref,
            "evidence_label": item.label,
            "case_labels": self._case_labels(item),
            "title": item.title,
            "version": version.number,
            "page_start": anchor.page_start,
            "page_end": anchor.page_end,
            "quote": (anchor.quote or anchor.description or "")[:QUOTE_LIMIT],
            "paper": paper,
            "paper_missing": missing,
        })
        self.records.add(("anchor", anchor.id, None))
        return ref

    def refs(self, anchors) -> list[str]:
        out = []
        for a in anchors:
            if a is None:
                continue
            r = self.source_ref(a)
            if r not in out:
                out.append(r)
        return out

    def authority_ref(self, pu) -> str:
        pin = pu.pinpoint
        key = (pin.authority_id, pin.id, pu.role)
        if key not in self._authority_refs:
            ref = f"L{len(self.authorities) + 1}"
            self._authority_refs[key] = ref
            self.authorities.append({"ref": ref, "citation": pin.authority.citation, "pinpoint": pin.label,
                                     "role": pu.role})
        self.record("pinpoint_use", pu)
        return self._authority_refs[key]

    # ---- dates
    def in_window(self, obj) -> bool:
        """True when the record's period overlaps the window; undated records stay (shown as unknown)."""
        if self.date_from is None and self.date_to is None:
            return True
        from .timeline import placement

        place = placement({"precision": obj.precision, "date_start": obj.date_start, "date_end": obj.date_end,
                           "range_meaning": obj.range_meaning, "time": None})
        lo, hi = place["_lo"], place["_hi"]
        if lo is None:
            return True
        lo_w = self.date_from or date.min
        hi_w = (self.date_to + timedelta(days=1)) if self.date_to else date.max
        return hi > lo_w and lo < hi_w


# ------------------------------------------------------------------ event sources


def _event_accounts(ctx: Ctx, event_ids) -> dict[int, list[EventAccount]]:
    """Accounts of these events that this proceeding may see (chronology's own rule)."""
    out: dict[int, list[EventAccount]] = defaultdict(list)
    qs = EventAccount.objects.filter(event_id__in=list(event_ids)).select_related(
        "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item", "evidence_use__claim",
    ).order_by("event_id", "id")
    for acc in qs:
        if ctx.gate.view.account_visible(acc):
            out[acc.event_id].append(acc)
    return out


def _accounts_ok(ctx: Ctx, accounts: list[EventAccount]) -> bool:
    return all(ctx.gate.source_ok(use=a.evidence_use, anchor=a.anchor) for a in accounts)


def _event_cleared(ctx: Ctx, event, accounts: list[EventAccount]) -> bool:
    """An event rests on the sources of its accounts: one failing source leaves the event out."""
    if _accounts_ok(ctx, accounts):
        return True
    ctx.omit("event", event.id)
    return False


def _record_event(ctx: Ctx, event, accounts: list[EventAccount]) -> list[str]:
    ctx.record("event", event)
    for a in accounts:
        ctx.record("event_account", a)
    return ctx.refs(_anchor_of(a) for a in accounts)


def _relation_sources(rel: EventRelation) -> list:
    return list(rel.sources.all())


def _relation_cleared(ctx: Ctx, rel: EventRelation) -> bool:
    if all(ctx.gate.source_ok(use=s.evidence_use, anchor=s.anchor) for s in _relation_sources(rel)):
        return True
    ctx.omit("event_relation", rel.id)
    return False


# ------------------------------------------------------------------ chronology


def _chronology(ctx: Ctx) -> dict:
    from . import timeline

    sc = ctx.scope
    tl = timeline.build(
        ctx.proceeding, [], lens=sc.kind, mode="strict", dimension="occurrence",
        claim=sc.id if sc.kind == "claim" else None, incident=sc.id if sc.kind == "incident" else None,
        date_from=ctx.date_from, date_to=ctx.date_to,
    )
    items = [i for i in tl["items"] if i["type"] == "event"]
    items += [i for i in tl["context"]["undated"] if i["type"] == "event"]
    ids = [i["event_id"] for i in items]
    events = Event.objects.in_bulk(ids)
    accounts = _event_accounts(ctx, ids)
    rows = []
    for item in items:
        event = events.get(item["event_id"])
        if event is None:
            continue
        accs = accounts.get(event.id, [])
        if not _event_cleared(ctx, event, accs):
            continue
        if item["competing_count"]:
            dispute = "Disputed"
        elif item["disputed"]:
            dispute = "Accounts differ"
        else:
            dispute = ""
        rows.append({
            "n": len(rows) + 1,
            "date_label": item["date_label"] or "Date unknown",
            "precision": PRECISION_TEXT.get(item["precision"], item["precision"]),
            "description": _clip(event.description, 2000),
            "dispute": dispute,
            "sources": _record_event(ctx, event, accs),
        })
    return {"chronology": {"rows": rows}}


# ------------------------------------------------------------------ matrix


def _matrix(ctx: Ctx) -> dict:
    from caseorg_legal.arguments.models import EvidenceUse
    from caseorg_legal.authorities.models import PinpointUse

    from ..models import FactualProposition, LegalElement, PropositionPosition
    from .issue_matrix import issue_matrix

    claim_local = ctx.scope.id if ctx.scope.kind == "claim" else None
    m = issue_matrix(ctx.proceeding, user=ctx.user, claim_local_id=claim_local)

    # Load the records behind the payload ids once.
    use_ids, prop_ids, pos_ids, pin_ids, el_ids = set(), set(), set(), set(), set()
    for c in m["claims"]:
        for p in c.get("authorities", []):
            pin_ids.add(p["id"])
        groups = [("claim", c["propositions"])] + [("el", e["propositions"]) for e in c["elements"]]
        for e in c["elements"]:
            el_ids.add(e["id"])
            for p in e["authorities"]:
                pin_ids.add(p["id"])
        for _, links in groups:
            for link in links:
                prop = link["proposition"]
                prop_ids.add(prop["id"])
                for d in ("supports", "contradicts", "context"):
                    use_ids |= {u["id"] for u in prop["evidence"][d]}
                pos_ids |= {pos["id"] for pos in prop["positions"]}
    uses = EvidenceUse.objects.select_related("anchor__version__evidence_item", "proposition", "claim").in_bulk(use_ids)
    props = FactualProposition.objects.in_bulk(prop_ids)
    positions = PropositionPosition.objects.select_related("anchor__version__evidence_item", "party__party").in_bulk(pos_ids)
    pins = PinpointUse.objects.select_related("pinpoint__authority").in_bulk(pin_ids)
    elements = LegalElement.objects.in_bulk(el_ids)
    claims = {c.id: c for c in ClaimIssue.objects.filter(id__in=[c["id"] for c in m["claims"]])}

    def prop_row(link: dict) -> dict | None:
        prop = props[link["proposition"]["id"]]
        payload = link["proposition"]
        by_dir: dict[str, list] = {}
        for d in ("supports", "contradicts", "context"):
            by_dir[d] = [uses[u["id"]] for u in payload["evidence"][d] if u["id"] in uses]
        all_uses = [u for d in by_dir.values() for u in d]
        if not all(ctx.gate.source_ok(use=u) for u in all_uses):
            ctx.omit("proposition", prop.id)
            return None
        ctx.record("proposition", prop)
        ctx.records.add(("element_proposition", link["link_id"], None))
        for u in all_uses:
            ctx.record("evidence_use", u)
        out_positions = []
        for pos_payload in payload["positions"]:
            pos = positions.get(pos_payload["id"])
            if pos is None:
                continue
            if pos.anchor_id is not None and not ctx.gate.anchor_ok(pos.anchor):
                ctx.omit("position", pos.id)
                continue
            ctx.record("position", pos)
            party = pos.party.party.display_name if pos.party_id else ""
            out_positions.append({"party": party, "stance": pos.get_stance_display()})
        return {
            "local_id": prop.local_id,
            "text": _clip(prop.text, 2000),
            "supporting": ctx.refs(u.anchor for u in by_dir["supports"]),
            "contrary": ctx.refs(u.anchor for u in by_dir["contradicts"]),
            "qualifying": ctx.refs(u.anchor for u in by_dir["context"]),
            "positions": out_positions,
        }, payload

    out_claims = []
    for c in m["claims"]:
        claim = claims[c["id"]]
        ctx.record("claim", claim)
        element_rows = []
        sections = [(elements[e["id"]], e) for e in c["elements"]]
        for el, e in sections:
            ctx.record("legal_element", el)
            props_out, gaps = [], []
            for link in e["propositions"]:
                got = prop_row(link)
                if got is None:
                    continue
                row, payload = got
                props_out.append(row)
                gaps += [f"{row['local_id']}: {g['message']}" for g in payload["gaps"]]
            element_rows.append({
                "label": el.label,
                "propositions": props_out,
                "authorities": [ctx.authority_ref(pins[p["id"]]) for p in e["authorities"] if p["id"] in pins],
                "gaps": ([g["message"] for g in e["gaps"]] + gaps) if ctx.private else [],
            })
        direct = [prop_row(link) for link in c["propositions"]]
        direct = [d for d in direct if d is not None]
        claim_pins = [ctx.authority_ref(pins[p["id"]]) for p in c.get("authorities", []) if p["id"] in pins]
        if direct or claim_pins:
            element_rows.append({
                "label": "The allegation as a whole",
                "propositions": [row for row, _ in direct],
                "authorities": claim_pins,
                "gaps": [f"{row['local_id']}: {g['message']}" for row, payload in direct for g in payload["gaps"]]
                if ctx.private else [],
            })
        out_claims.append({"local_id": claim.local_id, "title": claim.title, "elements": element_rows})
    return {"matrix": {"claims": out_claims}}


# ------------------------------------------------------------------ relationship


class _Diagrams:
    """Focused diagrams with global node (N…) and register (R…) numbering."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.node_ids: dict[str, str] = {}
        self.edge_refs: dict[str, tuple[str, str]] = {}  # projection edge id -> (E id, R ref)
        self.diagrams: list[dict] = []
        self.register: list[dict] = []

    def nid(self, key: str) -> str:
        if key not in self.node_ids:
            self.node_ids[key] = f"N{len(self.node_ids) + 1}"
        return self.node_ids[key]

    def edge(self, key: str, *, relation: str, src_label: str, dst_label: str, explanation: str,
             anchors) -> tuple[str, str]:
        if key not in self.edge_refs:
            ref = f"R{len(self.register) + 1}"
            self.edge_refs[key] = (f"E{len(self.register) + 1}", ref)
            self.register.append({"ref": ref, "relation": relation, "from": src_label, "to": dst_label,
                                  "explanation": explanation, "sources": self.ctx.refs(anchors)})
        return self.edge_refs[key]


def _relationship(ctx: Ctx) -> dict:
    from . import projection as P

    view_cfg: dict = {}
    families = None
    if ctx.scope.kind == "view":
        view_cfg = ctx.scope.obj.config or {}
        families = [f for f in view_cfg.get("families") or [] if f in P.FAMILIES] or None
    proj = P.build(ctx.proceeding, None, mode="strict", families=families)

    event_objs = {int(n.split(":")[1]): proj.nodes[n].obj for n in proj.nodes if n.startswith("event:")}
    accounts = _event_accounts(ctx, event_objs.keys())

    cleared: dict[int, bool] = {}

    def event_ok(eid: int) -> bool:
        if eid not in cleared:
            e = event_objs[eid]
            cleared[eid] = ctx.in_window(e) and _event_cleared(ctx, e, accounts.get(eid, []))
        return cleared[eid]

    def label_of(node_key: str) -> tuple[str, str]:
        node = proj.nodes[node_key]
        o = node.obj
        if node.kind == "event":
            return _clip(f"{o.date_label or 'Date unknown'} — {o.description}", 140), "event"
        if node.kind == "incident":
            return _clip(f"{o.local_id} {o.label}", 140), "incident"
        if node.kind == "party":
            return _clip(o.display_name, 140), "party"
        return _clip(str(o), 140), node.kind

    D = _Diagrams(ctx)

    def edge_info(eid: str) -> dict | None:
        """Gate one projection edge; None when it may not appear."""
        e = proj.edges[eid]
        prefix = eid.split(":", 1)[0]
        o = e.obj
        if prefix == "rel":
            if not _relation_cleared(ctx, o):
                return None
            return {"label": o.get_kind_display(), "explanation": o.explanation,
                    "anchors": [_anchor_of(s) for s in _relation_sources(o)], "record": ("event_relation", o)}
        if prefix == "member":
            return {"label": f"Member ({o.get_role_display()})", "explanation": o.note if ctx.private else "",
                    "anchors": [], "record": ("incident_event", o)}
        if prefix == "role":
            return {"label": o.get_role_display(), "explanation": o.note if ctx.private else "",
                    "anchors": [], "record": ("event_role", o)}
        return None

    edge_cache: dict[str, dict | None] = {}

    def edge_ok(eid: str) -> dict | None:
        if eid not in edge_cache:
            edge_cache[eid] = edge_info(eid)
        return edge_cache[eid]

    def node_ok(key: str) -> bool:
        node = proj.nodes.get(key)
        if node is None:
            return False
        if node.kind == "event":
            return event_ok(int(key.split(":")[1]))
        return node.kind in ("incident", "party")

    def event_sort(key: str):
        o = proj.nodes[key].obj
        return (o.date_start is None, o.date_start or date.max, o.id)

    def emit(title: str, node_keys: list[str], edge_ids: list[str]) -> None:
        keys = [k for k in node_keys if node_ok(k)]
        keyset = set(keys)
        nodes = []
        for k in keys:
            label, kind = label_of(k)
            nodes.append({"id": D.nid(k), "label": label, "kind": kind})
            o = proj.nodes[k].obj
            if kind == "event":
                _record_event(ctx, o, accounts.get(o.id, []))
            elif kind == "incident":
                ctx.record("incident", o)
        edges = []
        for eid in edge_ids:
            e = proj.edges[eid]
            if e.source not in keyset or e.target not in keyset:
                continue
            info = edge_ok(eid)
            if info is None:
                continue
            ctx.record(info["record"][0], info["record"][1])
            src_label, _ = label_of(e.source)
            dst_label, _ = label_of(e.target)
            edge_id, ref = D.edge(eid, relation=info["label"], src_label=src_label, dst_label=dst_label,
                                  explanation=info["explanation"], anchors=info["anchors"])
            edges.append({"id": edge_id, "from": D.nid(e.source), "to": D.nid(e.target), "label": info["label"],
                          "register": ref})
        if nodes:
            D.diagrams.append({"n": len(D.diagrams) + 1, "title": title, "nodes": nodes, "edges": edges})

    def adjacent(key: str, prefix: str) -> list[tuple[str, str]]:
        return [(eid, other) for eid, other, _rev in proj.adj.get(key, []) if eid.startswith(prefix + ":")]

    def chunks(seq: list, size: int) -> list[list]:
        return [seq[i:i + size] for i in range(0, len(seq), size)] or [[]]

    placed: dict[str, int] = {}  # event key -> diagram group number (for the cross-links diagram)
    scoped: set[str] = set()  # event keys the scope asked for (before clearance)

    def group_diagram(title: str, head: str | None, event_keys: list[str], group_no: int) -> None:
        scoped.update(k for k in event_keys if k.startswith("event:"))
        event_keys = sorted({k for k in event_keys if node_ok(k)}, key=event_sort)
        for k in event_keys:
            placed.setdefault(k, group_no)
        head_keys = [head] if head else []
        parties: list[str] = []
        party_edges: list[str] = []
        for k in event_keys:
            for eid, other in adjacent(k, "role"):
                if other not in parties:
                    parties.append(other)
                party_edges.append(eid)
        budget = DIAGRAM_MAX_NODES - len(head_keys)
        if len(event_keys) + len(parties) <= budget:
            parts = [(event_keys, parties)]
        else:  # too many: leave parties to their own lists and split the events
            parts = [(c, []) for c in chunks(event_keys, budget)]
        for i, (evs, pts) in enumerate(parts, start=1):
            t = title if len(parts) == 1 else f"{title} (part {i} of {len(parts)})"
            keys = head_keys + evs + pts
            ks = set(keys)
            eids = sorted({eid for k in keys for eid, _o, _r in proj.adj.get(k, [])
                           if eid.split(":", 1)[0] in ("member", "rel", "role")
                           and proj.edges[eid].source in ks and proj.edges[eid].target in ks},
                          key=P.natural_key)
            emit(t, keys, eids)

    sc = ctx.scope
    if sc.kind == "view":
        roots = [r for r in view_cfg.get("roots") or [] if isinstance(r, str) and proj.has(r)]
        depth = max(1, min(int(view_cfg.get("depth") or 1), P.MAX_DEPTH))
        node_ids, _edge_ids, _trunc = P.neighbourhood(proj, roots, depth) if roots else ([], [], False)
        scoped.update(n for n in node_ids if n.startswith("event:"))
        keys = [n for n in node_ids if proj.nodes[n].kind in ("event", "incident", "party") and node_ok(n)]
        for i, part in enumerate(chunks(keys, DIAGRAM_MAX_NODES), start=1):
            ks = set(part)
            eids = sorted({eid for k in part for eid, _o, _r in proj.adj.get(k, [])
                           if eid.split(":", 1)[0] in ("member", "rel", "role")
                           and proj.edges[eid].source in ks and proj.edges[eid].target in ks}, key=P.natural_key)
            for k in part:
                placed.setdefault(k, i)
            emit("Selected view" if len(keys) <= DIAGRAM_MAX_NODES else f"Selected view (part {i})", part, eids)
    else:
        if sc.kind == "incident":
            inc_keys = [f"incident:{sc.obj.id}"]
            if not proj.has(inc_keys[0]):
                raise not_found()
            loose: list[str] = []
        else:
            if sc.kind == "claim":
                claim_events = {f"event:{eid}" for eid in
                                ClaimEvent.objects.filter(claim=sc.obj).values_list("event_id", flat=True)}
                claim_events = {k for k in claim_events if proj.has(k)}
            else:
                claim_events = {k for k in proj.nodes if k.startswith("event:")}
            incs = set()
            for k in claim_events:
                for _eid, other in adjacent(k, "member"):
                    incs.add(other)
            inc_keys = sorted(incs, key=lambda k: _natural(proj.nodes[k].obj.local_id))
            in_any = {other for k in inc_keys for _eid, other in adjacent(k, "member")}
            loose = [k for k in claim_events if k not in in_any]
            if sc.kind == "case":
                # Whole case: events outside incidents only where they carry a recorded relation.
                loose = [k for k in loose if adjacent(k, "rel")]
        group_no = 0
        for k in inc_keys:
            group_no += 1
            inc = proj.nodes[k].obj
            members = [other for _eid, other in adjacent(k, "member")]
            group_diagram(f"Incident {inc.local_id}: {inc.label}", k, members, group_no)
        if loose:
            group_no += 1
            group_diagram("Events not grouped in an incident", None, loose, group_no)

    # Cross-group links: recorded relations between events shown in different diagrams.
    cross = []
    for eid, e in sorted(proj.edges.items(), key=lambda kv: P.natural_key(kv[0])):
        if not eid.startswith("rel:"):
            continue
        a, b = placed.get(e.source), placed.get(e.target)
        if a is None or b is None or a == b:
            continue
        if not (node_ok(e.source) and node_ok(e.target)) or edge_ok(eid) is None:
            continue
        cross.append(eid)
    batch_nodes: list[str] = []
    batch_edges: list[str] = []
    batches = []
    for eid in cross:
        e = proj.edges[eid]
        new = [k for k in (e.source, e.target) if k not in batch_nodes]
        if batch_nodes and len(batch_nodes) + len(new) > DIAGRAM_MAX_NODES:
            batches.append((batch_nodes, batch_edges))
            batch_nodes, batch_edges = [], []
            new = [e.source, e.target]
        batch_nodes += new
        batch_edges.append(eid)
    if batch_edges:
        batches.append((batch_nodes, batch_edges))
    for i, (ns, es) in enumerate(batches, start=1):
        title = "Links between incidents" if len(batches) == 1 else f"Links between incidents (part {i})"
        emit(title, sorted(ns, key=event_sort), es)

    # Relations inside the scope left out for the audience (an endpoint or a source not cleared). App count only.
    for eid, e in proj.edges.items():
        if not eid.startswith("rel:") or e.source not in scoped or e.target not in scoped:
            continue
        a, b = event_objs[int(e.source.split(":")[1])], event_objs[int(e.target.split(":")[1])]
        if not (ctx.in_window(a) and ctx.in_window(b)):
            continue
        if not (node_ok(e.source) and node_ok(e.target)):
            ctx.omit("event_relation", e.obj.id)
        else:
            edge_ok(eid)
    return {"relationship": {"diagrams": D.diagrams, "register": D.register}}


# ------------------------------------------------------------------ reasoning (proof, worksheet)


def _reasoning(ctx: Ctx):
    """Shown steps that pass the gate (fixpoint: a step relying on a left-out step is left out too)."""
    from . import reasoning_flags as rf

    r = rf.load(ctx.proceeding)
    ok: dict[int, bool] = {}
    for sid, s in r.steps.items():
        sources_ok = all(ctx.gate.source_ok(use=rs.evidence_use, anchor=rs.anchor) for rs in s.sources.all())
        premises_ok = all(ctx.gate.source_ok(use=p.evidence_use) for g in s.groups.all() for p in g.premises.all()
                          if p.evidence_use_id)
        ok[sid] = sources_ok and premises_ok
    changed = True
    while changed:
        changed = False
        for sid, s in r.steps.items():
            if ok[sid] and any(p.inference_id and not ok.get(p.inference_id, False)
                               for g in s.groups.all() for p in g.premises.all()):
                ok[sid] = False
                changed = True
    for sid, good in ok.items():
        if not good:
            ctx.omit("inference_step", sid)
    return r, {sid for sid, good in ok.items() if good}


def _conclusion_text(step: InferenceStep) -> str:
    if step.conclusion_proposition_id:
        p = step.conclusion_proposition
        return _clip(f"{p.local_id} {p.text}", 500)
    if step.conclusion_element_id:
        el = step.conclusion_element
        return _clip(f"{el.claim.local_id}: {el.label}", 500)
    c = step.conclusion_claim
    return _clip(f"{c.local_id} {c.title}", 500)


def _step_pins(ctx: Ctx, step_ids) -> dict[int, list]:
    from caseorg_legal.authorities.models import PinpointUse

    out: dict[int, list] = defaultdict(list)
    for pu in (PinpointUse.objects.filter(proceeding=ctx.proceeding, inference_id__in=list(step_ids))
               .select_related("pinpoint__authority").order_by("id")):
        out[pu.inference_id].append(pu)
    return out


PROOF_KEY = [
    {"term": "Jointly required", "meaning": "Every premise in the group is needed together."},
    {"term": "Alternatives (any one)", "meaning": "Any one premise in the group is enough."},
    {"term": "Context", "meaning": "Background only; not needed for the step."},
    {"term": "Contrary premise", "meaning": "A challenge disputing one premise."},
    {"term": "Competing cause", "meaning": "A challenge offering another explanation."},
    {"term": "Credibility concern", "meaning": "A challenge questioning a source."},
    {"term": "Rebuttal", "meaning": "A challenge saying the conclusion does not follow or is wrong."},
    {"term": "Undercutting", "meaning": "A challenge saying the premises do not lead to the conclusion."},
    {"term": "S1, S2 …", "meaning": "Sources, listed in the source index."},
    {"term": "L1, L2 …", "meaning": "Authorities, listed in the authority index."},
]


def _proof(ctx: Ctx) -> dict:
    from . import proof as proof_services
    from . import reasoning_flags as rf

    r, good = _reasoning(ctx)
    sc = ctx.scope
    if sc.kind == "case":
        roots = sorted(r.steps, key=lambda sid: _natural(r.steps[sid].local_id))
    else:
        if sc.kind == "view":
            cfg = (sc.obj.config or {}).get("scope") or {}
            kind, value = cfg.get("kind"), cfg.get("id")
            if kind not in proof_services.SCOPES:
                raise not_found()
        elif sc.kind == "claim":
            kind, value = "claim", sc.id
        else:
            kind, value = "argument", sc.id
        eps = list(ElementProposition.objects.filter(claim__proceeding=ctx.proceeding))
        _scope, roots, _nodes, _claim = proof_services._resolve(ctx.proceeding, r, kind, value, eps)
    # Roots, then the steps they rely on (premise chains), each once, in that order.
    order: list[int] = []
    queue = list(roots)
    while queue:
        sid = queue.pop(0)
        if sid in order or sid not in r.steps:
            continue
        order.append(sid)
        for g in r.steps[sid].groups.all():
            for p in g.premises.all():
                if p.inference_id:
                    queue.append(p.inference_id)
    order = [sid for sid in order if sid in good]
    pins = _step_pins(ctx, order)
    shown = set(order)
    steps = []
    for sid in order:
        s = r.steps[sid]
        ctx.record("inference_step", s)
        groups = []
        for g in s.groups.all():
            premises = []
            for p in g.premises.all():
                if p.proposition_id:
                    label, anchors = _clip(f"{p.proposition.local_id} {p.proposition.text}", 300), []
                    ctx.record("proposition", p.proposition)
                elif p.evidence_use_id:
                    label, anchors = rf.anchor_label(p.evidence_use.anchor), [p.evidence_use.anchor]
                    ctx.record("evidence_use", p.evidence_use)
                else:
                    label, anchors = f"{p.inference.local_id} (another step)", []
                premises.append({"label": label, "sources": ctx.refs(anchors)})
            groups.append({"label": g.label, "kind_label": g.get_kind_display(), "premises": premises})
        challenges = []
        for c in r.step_challenges(sid):
            if c.by_inference_id and c.by_inference_id not in shown:
                ctx.omit("inference_challenge", c.id)
                continue
            src_ok = all(ctx.gate.source_ok(use=rs.evidence_use, anchor=rs.anchor) for rs in c.sources.all())
            if not src_ok or (c.by_use_id and not ctx.gate.source_ok(use=c.by_use)):
                ctx.omit("inference_challenge", c.id)
                continue
            ctx.record("inference_challenge", c)
            anchors = [_anchor_of(rs) for rs in c.sources.all()]
            if c.by_use_id:
                anchors.insert(0, c.by_use.anchor)
            name = rf.challenger_name(c)
            challenges.append({
                "kind_label": c.get_kind_display(),
                "by": "" if name == "a challenge" else name,
                "reasoning": _clip(c.reasoning, 2000),
                "sources": ctx.refs(anchors),
            })
        step_sources = ctx.refs(_anchor_of(rs) for rs in s.sources.all())
        steps.append({
            "local_id": s.local_id,
            "conclusion": _conclusion_text(s),
            "reasoning": _clip(s.reasoning, 2000),
            "groups": groups,
            "challenges": challenges,
            "authorities": [ctx.authority_ref(pu) for pu in pins.get(sid, [])],
            "prompts": [f.get("text", "") for f in r.flags.get(sid, [])] if ctx.private else [],
            "sources": step_sources,  # additive: passages cited for the step itself
        })
    return {"proof": {"steps": steps, "key": PROOF_KEY}}


# ------------------------------------------------------------------ key events (private)


def _key_events(ctx: Ctx) -> dict:
    from . import metrics

    sc = ctx.scope
    out = metrics.key_events(
        ctx.proceeding, None, mode="strict", sort="priority",
        claim=sc.id if sc.kind == "claim" else None, incident=sc.id if sc.kind == "incident" else None,
        limit=metrics.MAX_LIMIT,
    )
    ids = [row["event"]["id"] for row in out["rows"]]
    events = Event.objects.in_bulk(ids)
    accounts = _event_accounts(ctx, ids)
    rows = []
    for row in out["rows"]:
        event = events.get(row["event"]["id"])
        if event is None or not ctx.in_window(event):
            continue
        accs = accounts.get(event.id, [])
        if not _event_cleared(ctx, event, accs):
            continue
        _record_event(ctx, event, accs)
        review = row.get("review") or {}
        if review:
            ctx.records.add(("key_event_review", review["id"], review["revision"]))
        rows.append({
            "date_label": event.date_label or "Date unknown",
            "description": _clip(event.description, 2000),
            "priority": review.get("priority_label", "") if review else "Not reviewed",
            "explanation": review.get("explanation", "") if review else "",
            "indicators": row.get("explanation", ""),
        })
    return {"key_events": {"rows": rows}}


# ------------------------------------------------------------------ worksheet (private)


def _worksheet(ctx: Ctx) -> dict:
    from caseorg_legal.arguments.models import Argument

    from . import gaps as gap_services

    r, good = _reasoning(ctx)
    qs = Argument.objects.filter(proceeding=ctx.proceeding).select_related("claim").order_by("claim_id", "order", "id")
    sc = ctx.scope
    if sc.kind == "claim":
        qs = qs.filter(claim=sc.obj)
    elif sc.kind == "argument":
        qs = qs.filter(id=sc.obj.id)
    gap_rows = gap_services.derive_all(ctx.proceeding, reasoning=r)
    by_claim: dict[str, list[str]] = defaultdict(list)
    for g in gap_rows:
        for c in g["_claims"]:
            by_claim[c].append(f"{g['type_label']}: {g['message']}")
    out = []
    for arg in qs:
        ctx.records.add(("argument", arg.id, None))
        steps = []
        for sid in sorted((sid for sid, s in r.steps.items() if s.argument_id == arg.id and sid in good),
                          key=lambda sid: _natural(r.steps[sid].local_id)):
            s = r.steps[sid]
            ctx.record("inference_step", s)
            steps.append(_clip(f"{s.local_id}: {_conclusion_text(s)} — {s.reasoning}", 1000))
        gaps = [line.strip() for line in (arg.open_questions or "").splitlines() if line.strip()]
        gaps += by_claim.get(arg.claim.local_id, [])[:30]
        out.append({"title": f"{arg.claim.local_id}: {arg.title}", "side": arg.get_side_display(), "steps": steps,
                    "gaps": gaps})
    return {"worksheet": {"arguments": out}}


# ------------------------------------------------------------------ legend


LEGEND = {
    "chronology": [
        {"key": "Date", "label": "Date as recorded",
         "description": "Shown with its recorded precision; a month or year is never turned into a day."},
        {"key": "Dispute", "label": "Disputed / Accounts differ",
         "description": "Disputed: a competing account is recorded. Accounts differ: an account gives another date."},
        {"key": "S1 …", "label": "Source", "description": "See the source index for the passage and paper location."},
    ],
    "matrix": [
        {"key": "Supporting", "label": "Supporting sources", "description": "Passages cited in support."},
        {"key": "Contrary", "label": "Contrary sources", "description": "Passages cited against."},
        {"key": "Qualifying", "label": "Qualifying sources", "description": "Passages giving context."},
        {"key": "S1 / L1", "label": "Source / authority",
         "description": "See the source index and the authority index."},
    ],
    "relationship": [
        {"key": "Box", "label": "Event", "description": "A recorded event, with its date as recorded."},
        {"key": "Rounded box", "label": "Incident", "description": "A group of events described together."},
        {"key": "Ellipse", "label": "Party", "description": "A person or organisation recorded as taking part."},
        {"key": "R1 …", "label": "Register number",
         "description": "Each line carries a number; the register gives the relation and its sources."},
        {"key": "N1 …", "label": "Diagram reference",
         "description": "A number for this diagram only; never an exhibit designation."},
    ],
    "proof": [
        {"key": "Step", "label": "Reasoning step", "description": "Someone's reasoning from premises to a conclusion."},
        {"key": "Challenge", "label": "Challenge", "description": "A recorded challenge to the step."},
        {"key": "S1 / L1", "label": "Source / authority",
         "description": "See the source index and the authority index."},
    ],
    "key_events": [
        {"key": "Priority", "label": "Your review", "description": "The priority you recorded, with your reason."},
        {"key": "Indicators", "label": "Structural indicators",
         "description": "Counts from the recorded links; not a measure of importance."},
    ],
    "worksheet": [
        {"key": "Steps", "label": "Reasoning steps", "description": "Steps recorded for the argument."},
        {"key": "Gaps", "label": "Open points", "description": "Open questions and gaps to work on."},
    ],
}

BUILDERS = {
    "chronology": _chronology,
    "matrix": _matrix,
    "relationship": _relationship,
    "proof": _proof,
    "key_events": _key_events,
    "worksheet": _worksheet,
}


def _filters(ctx: Ctx, kind: str) -> list[str]:
    out = ["Only material this case may see"]
    if ctx.audience == "shareable":
        out.append("Only material cleared for the court and the parties")
    if ctx.date_from or ctx.date_to:
        lo = ctx.date_from.isoformat() if ctx.date_from else "the earliest date"
        hi = ctx.date_to.isoformat() if ctx.date_to else "the latest date"
        out.append(f"Dates from {lo} to {hi} (undated records kept)")
    if ctx.edition is not None:
        out.append(f"Paper locations from {ctx.edition_label}")
    if kind == "relationship":
        out.append(f"Diagrams of at most {DIAGRAM_MAX_NODES} items each")
    return out


def _frozen_iso(frozen_at) -> str:
    if frozen_at is None:
        frozen_at = timezone.now()
    if isinstance(frozen_at, datetime):
        return frozen_at.astimezone(dt_timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return str(frozen_at)


def build(proceeding: Proceeding, user, request: dict, *, frozen_at=None) -> tuple[dict, int]:
    """``(SnapshotData, omitted_count)`` for a cleaned request (see ``export_jobs.clean_request``)."""
    kind = request.get("kind")
    audience = request.get("audience")
    if kind not in BUILDERS:
        raise AnalysisError("Choose what to export.")
    if audience not in ("private", "shareable"):
        raise AnalysisError("Choose the audience.")
    if audience == "shareable" and kind in PRIVATE_ONLY:
        raise AnalysisError("This kind of export is private work product and cannot be shared.")
    scope = resolve_scope(proceeding, user, kind, request.get("scope") or {}, audience=audience)
    date_from = parse_date(request.get("date_from"), "start")
    date_to = parse_date(request.get("date_to"), "end")
    if date_from and date_to and date_from > date_to:
        raise AnalysisError("The start date must not be after the end date.")
    edition = None
    if request.get("binder_edition_id") is not None:
        from caseorg_legal.binders.models import BinderEdition

        edition = BinderEdition.objects.select_related("binder").filter(
            id=request["binder_edition_id"], binder__proceeding=proceeding
        ).first()
        if edition is None:
            raise not_found()
        if not edition.is_frozen:
            raise AnalysisError("Choose a frozen binder edition.")

    ctx = Ctx(proceeding, user, audience, edition, scope, date_from, date_to)
    body = BUILDERS[kind](ctx)
    records = [{"kind": k, "id": i, "revision": rev} for k, i, rev in sorted(ctx.records, key=lambda t: (t[0], t[1]))]
    data = {
        "format": FORMAT,
        "kind": kind,
        "title": _clip(request.get("title") or "", 300) or default_title(kind, scope),
        "audience": audience,
        "proceeding": {"code": proceeding.code, "title": proceeding.title},
        "frozen_at": _frozen_iso(frozen_at),
        "binder_edition": (
            {"label": ctx.edition_label, "frozen_at": _frozen_iso(edition.frozen_at),
             "manifest_sha256": edition.manifest_sha256}
            if edition is not None else None
        ),
        "scope": scope.description,
        "filters": _filters(ctx, kind),
        "revisions": {"inputs_sha256": "", "records": records},
        "legend": LEGEND[kind],
        "notice": NOTICE[audience],
        **body,
        "sources": ctx.sources,
        "authorities": ctx.authorities,
    }
    data["revisions"]["inputs_sha256"] = inputs_sha256(data)
    return data, ctx.omitted_count


def inputs_sha256(data: dict) -> str:
    """Hash of everything the export rests on: content, sources and record revisions (not title or time)."""
    stable = {k: v for k, v in data.items() if k not in ("frozen_at", "title", "revisions")}
    stable["records"] = data["revisions"]["records"]
    return sha256(canonical(stable))


def default_title(kind: str, scope: Scope) -> str:
    return _clip(f"{dict(GraphSnapshot.Kind.choices)[kind]} — {scope.description}", 300)
