"""Pattern hypotheses.

A pattern is a hypothesis with review criteria, one proceeding's work product. Each member is an event or an
incident with a stated relation (candidate instance, reviewed instance, counterexample, context) and an
explanation, optionally citing a passage. Nothing here turns a cluster, a co-occurrence or a recurring party into
a finding of coordinated conduct: counts are counts of recorded members, the span is the dates they record and the
source-origin count is the count of distinct origins, never a weight.

Visibility (per proceeding, at read time): a member counts only while its event is linked to the pattern's
proceeding (an incident member: while the incident belongs to it; it contributes only its visible core events).
A cited passage is shown and counted only while ``SourceScope.anchor_visible``. Hidden members are omitted from
the detail, the counts, the span and the origin count, and their ids answer the generic 404.
"""

from __future__ import annotations

from datetime import date
from datetime import time as dtime

from django.db import IntegrityError, transaction
from django.db.models import Prefetch

from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.chronology.models import Event, EventLink, Precision
from caseorg_core.chronology.services import View
from caseorg_core.citations.models import Anchor
from caseorg_core.transcripts import places

from ..models import Incident, IncidentEvent, PatternHypothesis, PatternMember
from .common import AnalysisError, bump, check_revision, next_local_id, party_in, text_place
from .gaps import reader_href
from .incidents import account_anchor, core_span, date_sort_key, pages_label
from .origins import count_sources

PREFIX = "PAT-"
NOT_FOUND = "No such record in this proceeding."
NOTICE = "A hypothesis with review criteria; not a finding of coordinated conduct."
RELATION_ORDER = {r: i for i, r in enumerate(PatternMember.Relation.values)}


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


# ------------------------------------------------------------------ loading


def pattern_or_404(proceeding: Proceeding, local_id: str) -> PatternHypothesis:
    pattern = (
        PatternHypothesis.objects.select_related("proponent__party", "claim")
        .filter(proceeding=proceeding, local_id=local_id).first()
    )
    if pattern is None:
        raise not_found()
    return pattern


def _members_qs():
    return PatternMember.objects.select_related(
        "incident", "anchor__version__evidence_item",
    ).prefetch_related(
        Prefetch("event__links", queryset=EventLink.objects.only("id", "event_id", "proceeding_id")),
    ).order_by("id")


def _visible(member: PatternMember, proceeding: Proceeding) -> bool:
    if member.event_id:
        return any(link.proceeding_id == proceeding.id for link in member.event.links.all())
    return member.incident.proceeding_id == proceeding.id


def visible_members(pattern: PatternHypothesis, members: list[PatternMember] | None = None) -> list[PatternMember]:
    if members is None:
        members = list(_members_qs().filter(pattern=pattern))
    return [m for m in members if _visible(m, pattern.proceeding)]


def member_or_404(proceeding: Proceeding, member_id: int) -> PatternMember:
    member = _members_qs().select_related("pattern").filter(id=member_id, pattern__proceeding=proceeding).first()
    if member is None or not _visible(member, proceeding):
        raise not_found()
    return member


def incident_core_events(proceeding: Proceeding, incident_ids) -> dict[int, list[Event]]:
    """incident id -> its core events linked to the proceeding (the incident's own visibility rule)."""
    out: dict[int, list[Event]] = {i: [] for i in incident_ids}
    rows = (
        IncidentEvent.objects.filter(incident_id__in=list(incident_ids), role=IncidentEvent.Role.CORE,
                                     event__links__proceeding=proceeding)
        .select_related("event").distinct().order_by("id")
    )
    for m in rows:
        out[m.incident_id].append(m.event)
    return out


# ------------------------------------------------------------------ payloads


def _date_key(obj) -> tuple:
    if obj is None:
        return (1, date.max, 9, None, 0)
    return date_sort_key(obj, obj.id)


class Context:
    """Visible members of one or more patterns of a proceeding, loaded in bulk."""

    def __init__(self, proceeding: Proceeding, patterns: list[PatternHypothesis]):
        self.proceeding = proceeding
        self.sc = SourceScope(proceeding)
        by_pattern: dict[int, list[PatternMember]] = {p.id: [] for p in patterns}
        for m in _members_qs().filter(pattern__in=patterns):
            if _visible(m, proceeding):
                by_pattern[m.pattern_id].append(m)
        self.members = by_pattern
        places.prime([m.anchor for ms in by_pattern.values() for m in ms])
        inc_ids = {m.incident_id for ms in by_pattern.values() for m in ms if m.incident_id}
        self.cores = incident_core_events(proceeding, inc_ids)

    def events_of(self, m: PatternMember) -> list[Event]:
        """Dated or not: the member's own event, or an incident member's visible core events."""
        return [m.event] if m.event_id else list(self.cores.get(m.incident_id, []))

    def sort_key(self, m: PatternMember) -> tuple:
        events = [e for e in self.events_of(m) if e.precision != Precision.UNKNOWN and e.date_start]
        first = min(events, key=lambda e: date_sort_key(e, e.id)) if events else None
        k = _date_key(first)
        return (k[0], k[1], k[2], k[3] if first else dtime.min, RELATION_ORDER.get(m.relation, 9), m.id)

    def span(self, pattern: PatternHypothesis) -> dict | None:
        events = {
            e.id: e for m in self.members[pattern.id] for e in self.events_of(m)
            if e.precision != Precision.UNKNOWN and e.date_start
        }
        if not events:
            return None
        s = core_span(list(events.values()))
        return {"date_label": s["date_label"], "uncertain": s["uncertain"]}

    def counts(self, pattern: PatternHypothesis) -> dict:
        out: dict[str, int] = {}
        for m in self.members[pattern.id]:
            out[m.relation] = out.get(m.relation, 0) + 1
        return out

    def source(self, m: PatternMember) -> dict | None:
        a = m.anchor
        if a is None or not self.sc.anchor_visible(a):
            return None
        label = f"{a.version.evidence_item.label} {text_place(a) or pages_label(a.page_start, a.page_end)}".strip()
        return {"anchor_id": a.id, "label": label, "href": reader_href(self.proceeding.code, a)}

    def target(self, m: PatternMember) -> dict:
        if m.event_id:
            e = m.event
            return {"kind": "event", "id": e.id, "description": e.description, "date_label": e.date_label,
                    "precision": e.precision}
        inc = m.incident
        dated = [e for e in self.cores.get(inc.id, []) if e.precision != Precision.UNKNOWN and e.date_start]
        label = core_span(dated)["date_label"] if dated else "No dated core event"
        return {"kind": "incident", "id": inc.id, "local_id": inc.local_id, "label": inc.label, "date_label": label}

    def source_origins(self, pattern: PatternHypothesis) -> int:
        """Distinct origins among the members' visible cited passages and their events' visible accounts."""
        members = self.members[pattern.id]
        anchors = {m.anchor.id: m.anchor for m in members if m.anchor_id and self.sc.anchor_visible(m.anchor)}
        uses = {}
        event_ids = {e.id for m in members for e in self.events_of(m)}
        if event_ids:
            from caseorg_core.chronology.models import EventAccount

            view = View(self.proceeding)
            accounts = EventAccount.objects.filter(event_id__in=event_ids).select_related(
                "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
                "evidence_use__acquisition",
            )
            for acc in accounts:
                if not view.account_visible(acc):
                    continue
                if acc.evidence_use_id:
                    uses[acc.evidence_use_id] = acc.evidence_use
                elif (a := account_anchor(acc)) is not None:
                    anchors[a.id] = a
        if not anchors and not uses:
            return 0
        return count_sources(self.proceeding, uses=list(uses.values()), anchors=list(anchors.values()))["origins"]


def member_payload(ctx: Context, m: PatternMember) -> dict:
    return {
        "id": m.id,
        "relation": m.relation,
        "relation_label": m.get_relation_display(),
        "target": ctx.target(m),
        "explanation": m.explanation,
        "source": ctx.source(m),
    }


def summary(ctx: Context, p: PatternHypothesis) -> dict:
    return {
        "id": p.id,
        "local_id": p.local_id,
        "label": p.label,
        "status": p.status,
        "status_label": p.get_status_display(),
        "claim": p.claim.local_id if p.claim_id else None,
        "proponent": {"id": p.proponent.id, "name": p.proponent.party.name} if p.proponent_id else None,
        "counts": ctx.counts(p),
        "span": ctx.span(p),
        "revision": p.revision,
    }


def detail(p: PatternHypothesis) -> dict:
    show_kept(([p], "proponent"))
    ctx = Context(p.proceeding, [p])
    members = sorted(ctx.members[p.id], key=ctx.sort_key)
    return {
        **summary(ctx, p),
        "proposition": p.proposition,
        "criteria": p.criteria,
        "rationale": p.rationale,
        "members": [member_payload(ctx, m) for m in members],
        "source_origins": ctx.source_origins(p),
        "notice": NOTICE,
    }


def list_patterns(proceeding: Proceeding) -> list[dict]:
    patterns = list(
        PatternHypothesis.objects.select_related("proponent__party", "claim").filter(proceeding=proceeding)
    )
    show_kept((patterns, "proponent"))
    ctx = Context(proceeding, patterns)
    patterns.sort(key=lambda p: _natural(p.local_id))
    return [summary(ctx, p) for p in patterns]


def _natural(local_id: str) -> tuple:
    head = local_id.rstrip("0123456789")
    tail = local_id[len(head):]
    return (head, int(tail) if tail else 0, local_id)


# ------------------------------------------------------------------ writes


def _claim_in(proceeding: Proceeding, local_id) -> ClaimIssue | None:
    if local_id in (None, ""):
        return None
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=str(local_id)).first()
    if claim is None:
        raise not_found()
    return claim


def _apply(pattern: PatternHypothesis, data: dict) -> None:
    for key in ("label", "proposition"):
        if key in data:
            value = (data[key] or "").strip()
            if not value:
                raise AnalysisError("Name the pattern and state it neutrally." if key == "label"
                                    else "State what the pattern would be.")
            setattr(pattern, key, value)
    for key in ("criteria", "rationale"):
        if key in data:
            setattr(pattern, key, (data[key] or "").strip())
    if "status" in data:
        if data["status"] not in PatternHypothesis.Status.values:
            raise AnalysisError("Choose the pattern's review status.")
        pattern.status = data["status"]
    if "proponent_id" in data:
        try:
            pattern.proponent = party_in(pattern.proceeding, data["proponent_id"])
        except AnalysisError:
            raise not_found() from None  # another proceeding's party: the generic 404
    if "claim" in data:
        pattern.claim = _claim_in(pattern.proceeding, data["claim"])


def create_pattern(*, proceeding: Proceeding, user, data: dict) -> PatternHypothesis:
    if not (data.get("label") or "").strip():
        raise AnalysisError("Name the pattern and state it neutrally.")
    if not (data.get("proposition") or "").strip():
        raise AnalysisError("State what the pattern would be.")
    with transaction.atomic():
        existing = list(
            PatternHypothesis.objects.select_for_update().filter(proceeding=proceeding)
            .values_list("local_id", flat=True)
        )
        pattern = PatternHypothesis(proceeding=proceeding, created_by=user,
                                    local_id=next_local_id(existing, PREFIX, proceeding=proceeding))
        _apply(pattern, data)
        pattern.save()
    return pattern


def update_pattern(*, pattern: PatternHypothesis, data: dict) -> PatternHypothesis:
    with transaction.atomic():
        p = PatternHypothesis.objects.select_for_update().get(id=pattern.id)
        check_revision(p, data.get("revision"))
        _apply(p, data)
        bump(p)
        p.save()
    return pattern_or_404(p.proceeding, p.local_id)


def delete_pattern(pattern: PatternHypothesis) -> None:
    with transaction.atomic():
        pattern.delete()  # members cascade


def _anchor_in(proceeding: Proceeding, anchor_id) -> Anchor | None:
    if anchor_id in (None, ""):
        return None
    anchor = Anchor.objects.select_related("version__evidence_item").filter(id=anchor_id).first()
    if anchor is None or not SourceScope(proceeding).anchor_visible(anchor):
        raise not_found()
    return anchor


def _relation(value) -> str:
    value = value or PatternMember.Relation.CANDIDATE
    if value not in PatternMember.Relation.values:
        raise AnalysisError("Choose how the item relates to the pattern.")
    return value


def add_member(*, pattern: PatternHypothesis, user, data: dict) -> PatternMember:
    proceeding = pattern.proceeding
    event_id, incident_ref = data.get("event_id"), data.get("incident")
    if bool(event_id) == bool(incident_ref):
        raise AnalysisError("Choose one event or one incident.")
    event = incident = None
    if event_id:
        event = Event.objects.filter(id=event_id, links__proceeding=proceeding).first()
        if event is None:
            raise not_found()
    else:
        qs = Incident.objects.filter(proceeding=proceeding)
        ref = str(incident_ref)
        incident = (qs.filter(id=int(ref)) if ref.isdigit() else qs.filter(local_id=ref)).first()
        if incident is None:
            raise not_found()
    anchor = _anchor_in(proceeding, data.get("anchor_id"))
    try:
        with transaction.atomic():
            return PatternMember.objects.create(
                pattern=pattern, event=event, incident=incident, relation=_relation(data.get("relation")),
                explanation=(data.get("explanation") or "").strip(), anchor=anchor, created_by=user,
            )
    except IntegrityError as exc:
        raise AnalysisError("That item is already part of this pattern.", 409, "duplicate") from exc


def update_member(*, member: PatternMember, data: dict) -> PatternMember:
    proceeding = member.pattern.proceeding
    if "relation" in data:
        member.relation = _relation(data["relation"])
    if "explanation" in data:
        member.explanation = (data["explanation"] or "").strip()
    if "anchor_id" in data:
        member.anchor = _anchor_in(proceeding, data["anchor_id"])
    member.save()
    return member_or_404(proceeding, member.id)


def member_response(member: PatternMember) -> dict:
    ctx = Context(member.pattern.proceeding, [member.pattern])
    return member_payload(ctx, member)
