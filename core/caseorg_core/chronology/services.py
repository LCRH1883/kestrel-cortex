"""Chronology reads and writes. Every read is computed per proceeding at request time.

Visibility in proceeding P:
- an event: it has an EventLink to P;
- an account: its event is visible, it is not tied to another proceeding, and
  its evidence (evidence use or anchor) is permitted in P (cases.extensions.source_scope,
  which wraps documents.scope);
- a role: its event is visible;
- a relationship: both events are visible, it is not tied to another
  proceeding, and every one of its sources is permitted in P;
- a claim link: the claim belongs to P.

A view over several proceedings is the union of what each one may see, with
every row tagged by the proceedings it is visible in. An event appears once
however many proceedings link it. Nothing is ever shown in one proceeding
because another one may see it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q

from caseorg_core.cases import case_people, extensions
from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import ClaimIssue, Party, PartyGroup, Proceeding
from caseorg_core.cases.parties import NOT_A_PARTY_ROLES, group_members
from caseorg_core.cases.roles import counted
from caseorg_core.extraction.pdf import normalize_for_search

from . import account_marks, date_compare
from .models import (
    QUALIFIER_RANK,
    ClaimEvent,
    DateQualifier,
    Event,
    EventAccount,
    EventLink,
    EventRelation,
    EventTag,
    RelationSource,
    EventRole,
    Precision,
    RangeMeaning,
    normalize_date,
)

PRECISION_RANK = {Precision.DAY: 0, Precision.MONTH: 1, Precision.YEAR: 2, Precision.UNKNOWN: 3}
CLAIM_ROLE_ORDER = {ClaimEvent.Role.CORE: 0, ClaimEvent.Role.EARLIER_CONTEXT: 1, ClaimEvent.Role.LATER_CONTEXT: 2}


class ChronologyError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ visibility


@dataclass
class View:
    """What one proceeding may see of the chronology."""

    proceeding: Proceeding
    sc: Any = field(init=False)  # the product's source check (cases.extensions.source_scope)

    def __post_init__(self):
        self.sc = extensions.source_scope(self.proceeding)

    @property
    def code(self) -> str:
        return self.proceeding.code

    def event_visible(self, event: Event) -> bool:
        return any(link.proceeding_id == self.proceeding.id for link in event.links.all())

    def account_visible(self, account: EventAccount) -> bool:
        if account.proceeding_id not in (None, self.proceeding.id):
            return False
        return self.sc.sources_visible(use=account.evidence_use, anchor=account.anchor)

    def relation_visible(self, rel: EventRelation, other: Event) -> bool:
        if rel.proceeding_id not in (None, self.proceeding.id):
            return False
        if not self.event_visible(other):
            return False
        # Derived reasoning inherits every source's restrictions: all must be permitted here.
        return all(
            self.sc.sources_visible(use=src.evidence_use, anchor=src.anchor) for src in rel.sources.all()
        )


def _events_qs():
    return Event.objects.prefetch_related(
        Prefetch("links", queryset=EventLink.objects.select_related("proceeding")),
        Prefetch(
            "accounts",
            queryset=EventAccount.objects.select_related(
                "party", "proceeding", "anchor__version__evidence_item",
                "evidence_use__anchor__version__evidence_item", "evidence_use__claim",
            ),
        ),
        Prefetch("roles", queryset=EventRole.objects.select_related("party")),
        Prefetch(
            "relations_out",
            queryset=EventRelation.objects.select_related("to_event", "proponent")
            .prefetch_related("to_event__links", Prefetch(
                "sources",
                queryset=RelationSource.objects.select_related(
                    "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
                    "evidence_use__claim", "evidence_use__proposition",
                ),
            )),
        ),
        Prefetch(
            "relations_in",
            queryset=EventRelation.objects.select_related("from_event", "proponent")
            .prefetch_related("from_event__links", Prefetch(
                "sources",
                queryset=RelationSource.objects.select_related(
                    "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
                    "evidence_use__claim", "evidence_use__proposition",
                ),
            )),
        ),
        Prefetch("claim_links", queryset=ClaimEvent.objects.select_related("claim__proceeding")),
        Prefetch("event_tags", queryset=EventTag.objects.select_related("tag")),
    )


def _source_anchors(events: list[Event]):
    """Every passage these events, their accounts and their relations cite (some may not be shown)."""
    for event in events:
        relations = [*event.relations_out.all(), *event.relations_in.all()]
        for source in [*event.accounts.all(), *(s for rel in relations for s in rel.sources.all())]:
            yield source.evidence_use.anchor if source.evidence_use is not None else source.anchor


def visible_events(proceeding: Proceeding):
    return Event.objects.filter(links__proceeding=proceeding)


def event_or_404(proceeding: Proceeding, event_id: int) -> Event:
    event = _events_qs().filter(id=event_id, links__proceeding=proceeding).first()
    if event is None:
        raise ChronologyError("No such event in this proceeding.", 404)
    return event


# ------------------------------------------------------------------ payloads


def _where(anchor) -> str:
    from caseorg_core.citations.services import anchor_locator, locator_label

    return locator_label(anchor.version, anchor, anchor_locator(anchor))


def _source_payload(account_or_rel, primary: View) -> dict | None:
    from caseorg_core.transcripts import places

    use = getattr(account_or_rel, "evidence_use", None)
    anchor = use.anchor if use is not None else account_or_rel.anchor
    if anchor is None:
        return None
    out = {
        "anchor_id": anchor.id,
        "item_id": anchor.version.evidence_item_id,
        "label": anchor.version.evidence_item.label,
        "version": anchor.version.number,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        # Where the passage is, for people: "PDF p. 5", "messages 3–5", "lines 3–4 (§ Notes)".
        "where": _where(anchor),
        "quote": anchor.quote or anchor.description,
        **places.words_field(anchor),  # a transcript's lines, as a screen shows them
    }
    # The use's interpretation belongs to its own proceeding.
    if use is not None and use.proceeding_id == primary.proceeding.id:
        out["use"] = {"id": use.id, "claim": use.claim.local_id if use.claim_id else None,
                      "target": use.target_label, "direction": use.direction, "explanation": use.explanation}
    return out


def _account_payload(acc: EventAccount, event: Event, visible_in: list[str], primary: View) -> dict:
    mark = date_compare.compare(event, acc)
    return {
        "id": acc.id,
        "relation": acc.relation,
        "relation_label": acc.get_relation_display(),
        "party": {"id": acc.party.id, "name": acc.party.name} if acc.party else None,
        "source_text": acc.source_text,
        **_date_fields(acc),
        "differs_from_event": mark["mark"] in (date_compare.DIFFERENT, date_compare.DIFFERENT_TIME),
        "date_mark": mark,
        "wording": acc.wording,
        "recorded_on": acc.recorded_on,
        "this_case_only": acc.proceeding_id is not None,
        "source": _source_payload(acc, primary),
        "notes": acc.notes,
        "visible_in": visible_in,
    }


def _date_fields(obj) -> dict:
    return {
        "precision": obj.precision,
        "date_start": obj.date_start,
        "date_end": obj.date_end,
        "range_meaning": obj.range_meaning,
        "time": obj.time_label,
        "timezone": obj.timezone,
        "date_text": obj.date_text,
        "date_qualifier": obj.date_qualifier,
        "manual_order": obj.manual_order,
        "date_label": obj.date_label,
    }


def event_payload(event: Event, views: list[View], primary: View | None = None, *,
                  strict: bool = False) -> dict | None:
    """The event as the given proceedings may see it, or None if none of them can.

    strict: only what the primary (viewing) proceeding may see. Compared cases then
    only add badges saying where the same event, account or relation also appears."""
    primary = primary or views[0]
    seeing = [v for v in views if v.event_visible(event)]
    if not seeing or (strict and primary not in seeing):
        return None
    accounts = []
    for acc in event.accounts.all():
        visible_in = [v.code for v in seeing if v.account_visible(acc)]
        if strict and primary.code not in visible_in:
            continue
        if visible_in:
            accounts.append(_account_payload(acc, event, visible_in, primary))
    relations = []
    for rel, other, direction in [(r, r.to_event, "out") for r in event.relations_out.all()] + [
        (r, r.from_event, "in") for r in event.relations_in.all()
    ]:
        visible_in = [v.code for v in seeing if v.relation_visible(rel, other)]
        if not visible_in or (strict and primary.code not in visible_in):
            continue
        relations.append({
            "id": rel.id,
            "kind": rel.kind,
            "kind_label": rel.get_kind_display(),
            "direction": direction,
            "other": {"id": other.id, "description": other.description, "date_label": other.date_label},
            "explanation": rel.explanation,
            "review_status": rel.review_status,
            "dispute_state": rel.dispute_state,
            "proponent": rel.proponent.display_name if rel.proponent_id else None,
            # First source, for screens that show one; "sources" has them all with their direction.
            "source": next((_source_payload(s, primary) for s in rel.sources.all()), None),
            "sources": [
                {**(_source_payload(s, primary) or {}), "direction": s.direction, "note": s.explanation}
                for s in rel.sources.all()
            ],
            "visible_in": visible_in,
        })
    # Claims belong to one proceeding; strict mode shows only the viewing one's.
    codes = {v.proceeding.id: v.code for v in ([primary] if strict else seeing)}
    claims = [
        {"case": codes[cl.claim.proceeding_id], "claim": cl.claim.local_id, "title": cl.claim.title,
         "role": cl.role, "role_label": cl.get_role_display()}
        for cl in event.claim_links.all() if cl.claim.proceeding_id in codes
    ]
    competing = [a for a in accounts if a.get("relation") == EventAccount.Relation.COMPETING]
    return {
        "id": event.id,
        "description": event.description,
        "kind": event.kind,
        "kind_label": event.get_kind_display(),
        **_date_fields(event),
        "dated": event.precision != Precision.UNKNOWN,
        "cases": [v.code for v in seeing],
        "claims": claims,
        "accounts": accounts,
        "account_count": len(accounts),
        "roles": [
            {"id": r.id, "party": {"id": r.party.id, "name": r.party.name}, "role": r.role,
             "role_label": r.get_role_display(), "note": r.note}
            for r in event.roles.all()
        ],
        "relations": relations,
        "disputed": bool(competing or date_compare.conflicting(event, accounts)),
        "competing_count": len(competing),
        "later_account_count": sum(1 for a in accounts if a["relation"] == EventAccount.Relation.LATER_ACCOUNT),
        "tags": sorted((et.tag.name for et in event.event_tags.all()), key=str.lower),
        "notes": event.notes,
        "archived": event.archived_at is not None,
        "archived_at": event.archived_at,
        "merged_into": event.merged_into_id,
        "created_at": event.created_at,
    }


def sort_key(e: dict):
    """Dated rows by date; "before" just ahead of its date and "after" just behind it; then coarser precision.
    Undated rows last, in their manual order (rows without one after those with one), then as added."""
    if not e["dated"]:
        order = e.get("manual_order")
        return (1, date.max, order is None, order or 0, 9, e["id"])
    rank = QUALIFIER_RANK.get(e.get("date_qualifier") or DateQualifier.ON, 1) if not e.get("date_end") else 1
    clock = e.get("time")
    return (0, e["date_start"], rank, PRECISION_RANK[e["precision"]], clock is None, clock or "", e["id"])


def timeline(
    proceeding: Proceeding, *, compare: list[Proceeding] | None = None, claim: ClaimIssue | None = None,
    party_id: int | None = None, kind: str | None = None, mode: str = "all",
    party_ids: list[int] | None = None, group_ids: list[int] | None = None,
    filters: list[dict] | None = None, archived: str = "hide", sort: str = "date",
    date_from: date | None = None, date_to: date | None = None, own_order=(),
    marks: list[int] | None = None,
) -> dict:
    """mode "all": everything each compared case may see, badged by case.
    mode "strict": only what this proceeding may see; other cases only add badges.

    The grid's own choices apply to rows already visible: ``filters`` (filter rows, see ``grid.FIELDS``),
    ``archived`` (hide, include or only), ``sort`` (``grid.SORTS``, or "custom" with ``own_order``) and a date window. ``total`` counts the rows
    before those choices (archived rows left out unless asked for), so the list can say "18 of 212 events". ``marks``
    (party ids, the first is the base) adds ``account_marks``: what those people's accounts of each event differ in."""
    strict = mode == "strict"
    primary = View(proceeding)
    views = [primary] + [View(p) for p in (compare or []) if p.id != proceeding.id]
    ids = [v.proceeding.id for v in views]
    qs = _events_qs().filter(links__proceeding_id__in=ids).distinct()
    if claim is not None:
        qs = qs.filter(claim_links__claim=claim)
    if kind:
        qs = qs.filter(kind=kind)
    people = set(party_ids or ())
    if party_id is not None:
        people.add(party_id)
    if group_ids:
        groups = PartyGroup.objects.filter(proceeding=proceeding, id__in=group_ids)
        people.update(member.party_id for group in groups for member in group_members(group))
    people = with_merged(people) if people else people
    filter_by_person = bool(people or group_ids)
    if archived == "hide":
        # An archived event a filed pleading or frozen binder edition cites stays in every list (it is shown as
        # archived), so no court-facing view loses it. Archiving refuses those events, but a citation can come later.
        from .guards import cited

        archived_ids = list(qs.filter(archived_at__isnull=False).values_list("id", flat=True))
        keep = list(cited(archived_ids)) if archived_ids else []
        qs = qs.filter(Q(archived_at__isnull=True) | Q(id__in=keep))
    elif archived == "only":
        qs = qs.filter(archived_at__isnull=False)
    from caseorg_core.transcripts import places

    found = list(qs)
    places.prime(_source_anchors(found))  # transcript page and line, looked up together
    events = []
    for event in found:
        payload = event_payload(event, views, primary, strict=strict)
        if payload is None:
            continue
        if filter_by_person and not _involves(payload, people):
            continue
        if claim is not None:
            link = next((cl for cl in event.claim_links.all() if cl.claim_id == claim.id), None)
            payload["claim_role"] = link.role if link else None
            payload["claim_role_label"] = link.get_role_display() if link else None
        events.append(payload)
    from . import grid

    total = len(events)
    events = grid.narrow(events, proceeding.code, filters or [], date_from=date_from, date_to=date_to)
    grid.order(events, sort, own_order)
    if claim is not None:
        events.sort(key=lambda e: CLAIM_ROLE_ORDER.get(e.get("claim_role"), 9))
    return {
        **({"account_marks": account_marks.people_marks(events, marks)} if marks else {}),
        "total": total,
        "sort": sort,
        "filters": filters or [],
        "proceeding": proceeding.code,
        "cases": [v.code for v in views],
        "mode": "strict" if strict else "all",
        "claim": claim.local_id if claim else None,
        "events": events,
        "parties": _parties(events),
        # Choices for new accounts and roles: this proceeding's parties, witnesses and other people.
        "party_options": _party_options(proceeding),
    }


def _party_options(proceeding: Proceeding) -> list[dict]:
    """One row per person (accounts and roles name the person, not the role). Someone with several roles is
    listed once, under the role that comes first in the title; "role" stays the readable label."""
    rows: dict[int, dict] = {}
    # "removed" sorts last, so a person's current role is seen first.
    parties = counted(proceeding.parties.select_related("party").exclude(role__in=NOT_A_PARTY_ROLES))
    for pp in parties.order_by("status", "role", "order", "party__name"):
        if pp.party_id in rows:
            continue
        rows[pp.party_id] = {
            "id": pp.party_id, "name": pp.party.name, "short_name": pp.party.short_name,
            "role": pp.get_role_display(), "role_code": pp.role, "status": pp.status,
        }
    # Witnesses and the case's other people, as the product module records them.
    others = {k: v for k, v in case_people.members(proceeding).items() if k not in rows}
    for party in Party.objects.filter(id__in=others):
        rows[party.id] = {"id": party.id, "name": party.name, "short_name": party.short_name,
                          "role": others[party.id], "role_code": "", "status": ""}
    return sorted(rows.values(), key=lambda r: r["name"].lower())


def _involves(payload: dict, party_ids: set[int]) -> bool:
    return any(r["party"]["id"] in party_ids for r in payload["roles"]) or any(
        a["party"] and a["party"]["id"] in party_ids for a in payload["accounts"]
    )


def _parties(events: list[dict]) -> list[dict]:
    seen: dict[int, str] = {}
    for e in events:
        for r in e["roles"]:
            seen[r["party"]["id"]] = r["party"]["name"]
        for a in e["accounts"]:
            if a["party"]:
                seen[a["party"]["id"]] = a["party"]["name"]
    return [{"id": k, "name": v} for k, v in sorted(seen.items(), key=lambda kv: kv[1])]


def claim_events(proceeding: Proceeding, claim: ClaimIssue) -> list[dict]:
    """The claim timeline for the worksheet brief (core first, then context, unknown dates last)."""
    return timeline(proceeding, claim=claim)["events"]


# ------------------------------------------------------------------ writes


DATE_KEYS = ("precision", "date_start", "date_end", "range_meaning", "time", "timezone", "date_text",
             "date_qualifier", "manual_order")


def _dates(data: dict, prefix: str = "") -> dict:
    precision = data.get("precision") or Precision.DAY
    start, end = data.get("date_start"), data.get("date_end")
    extra = {
        "range_meaning": data.get("range_meaning") or RangeMeaning.LASTED,
        "time": data.get("time"),
        "timezone": (data.get("timezone") or "").strip(),
        "date_text": (data.get("date_text") or "").strip(),
        "date_qualifier": data.get("date_qualifier") or DateQualifier.ON,
        "manual_order": data.get("manual_order"),
    }
    if extra["date_qualifier"] not in DateQualifier.values:
        raise ChronologyError("A date is on, about, before or after the day given.")
    if extra["timezone"]:
        try:
            ZoneInfo(extra["timezone"])
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ChronologyError("Unknown time zone; use a name like America/Vancouver.") from exc
    if extra["time"] is not None and precision != Precision.DAY:
        raise ChronologyError("A time of day needs a date recorded to the day.")
    if extra["timezone"] and extra["time"] is None:
        raise ChronologyError("A time zone needs a time of day.")
    if precision == Precision.UNKNOWN:
        if start or end:
            raise ChronologyError("An unknown date cannot have a start or end date.")
        return {**extra, "precision": precision, "date_start": None, "date_end": None,
                "range_meaning": RangeMeaning.LASTED, "date_qualifier": DateQualifier.ON}
    if start is None:
        raise ChronologyError("Enter a date, or choose Unknown precision.")
    start = normalize_date(start, precision)
    end = normalize_date(end, precision) if end else None
    if end is not None and end < start:
        raise ChronologyError("The end of the range is before its start.")
    if end == start:
        end = None
    if end is None:
        extra["range_meaning"] = RangeMeaning.LASTED
    else:
        extra["date_qualifier"] = DateQualifier.ON  # a range says its own meaning (lasted or between)
    return {**extra, "precision": precision, "date_start": start, "date_end": end}


@transaction.atomic
def create_event(
    *, proceeding: Proceeding, user, description: str, kind: str = Event.Kind.CORE, dates: dict,
    claim: ClaimIssue | None = None, claim_role: str = ClaimEvent.Role.CORE, is_synthetic: bool = False,
    source: dict | None = None, more_sources: list[dict] | None = None, people: list[dict] | None = None,
    things: list[dict] | None = None, notes: str = "",
) -> Event:
    """``source`` ({anchor_id, source_text?, wording?}): the passage the event is taken from, saved in the same
    transaction as its first account, so an event never exists without the source it was made from.
    ``more_sources``: further passages, each one more account. ``people``: [{party_id, role}] linked by name in the
    wording, each saved as an EventRole (only people of this case). ``things``: [{thing_id}] places and things named
    in the wording, each linked as "mentioned" (only this case's)."""
    if not description.strip():
        raise ChronologyError("Describe the event.")
    event = Event.objects.create(
        description=description.strip(), kind=kind, created_by=user, is_synthetic=is_synthetic,
        notes=(notes or "").strip(), **_dates(dates)
    )
    EventLink.objects.create(event=event, proceeding=proceeding)
    if claim is not None:
        link_claim(event=event, proceeding=proceeding, claim=claim, role=claim_role)
    if source:
        add_account(event=event, proceeding=proceeding, user=user, data=source)
    for extra in more_sources or ():
        add_account(event=event, proceeding=proceeding, user=user, data=extra)
    if people:
        from .capture import check_people

        for entry in check_people(proceeding, people):
            add_role(event=event, party_id=entry["party_id"], role=entry["role"])
    if things:
        from .capture import link_things

        link_things(proceeding, event, things)
    return event


@transaction.atomic
def update_event(*, event: Event, data: dict) -> Event:
    if any(k in data for k in DATE_KEYS):
        merged = {**{k: getattr(event, k) for k in DATE_KEYS}, **{k: v for k, v in data.items() if k in DATE_KEYS}}
        for k, v in _dates(merged).items():
            setattr(event, k, v)
    for k in ("description", "kind", "notes"):
        if k in data:
            setattr(event, k, data[k].strip() if k != "kind" else data[k])
    if not event.description:
        raise ChronologyError("Describe the event.")
    event.save()
    return event


def share_event(*, event: Event, to: Proceeding) -> EventLink:
    link, _ = EventLink.objects.get_or_create(event=event, proceeding=to)
    return link


@transaction.atomic
def unlink_event(*, event: Event, proceeding: Proceeding) -> bool:
    """Remove the event from this proceeding; delete it when no proceeding links it any more."""
    ClaimEvent.objects.filter(event=event, claim__proceeding=proceeding).delete()
    EventLink.objects.filter(event=event, proceeding=proceeding).delete()
    if not EventLink.objects.filter(event=event).exists():  # not the prefetched cache
        event.accounts.all().delete()
        event.delete()
        return True
    return False


def link_claim(*, event: Event, proceeding: Proceeding, claim: ClaimIssue, role: str, replace: bool = True) -> ClaimEvent:
    if claim.proceeding_id != proceeding.id:
        raise ChronologyError("That allegation belongs to another proceeding.", 404)
    if not EventLink.objects.filter(event=event, proceeding=proceeding).exists():
        raise ChronologyError("No such event in this proceeding.", 404)
    link, created = ClaimEvent.objects.get_or_create(claim=claim, event=event, defaults={"role": role})
    if not created and not replace:
        raise ChronologyError("Already linked. Review any role change on the chronology.", 409)
    if not created and link.role != role:
        link.role = role
        link.save(update_fields=["role"])
    return link


def add_account(*, event: Event, proceeding: Proceeding, user, data: dict) -> EventAccount:
    use = anchor = None
    if data.get("use_id"):
        use = next(iter(extensions.visible_uses(proceeding, id=data["use_id"])), None)
        if use is None:
            raise ChronologyError("No such evidence use in this proceeding.", 404)
    if data.get("anchor_id"):
        if use is not None:
            raise ChronologyError("Cite either an evidence use or a passage, not both.")
        from caseorg_core.citations.api import anchor_in_scope

        anchor = anchor_in_scope(proceeding, data["anchor_id"])
    party = None
    if data.get("party_id"):
        party = Party.objects.filter(id=data["party_id"]).first()
        if party is None:
            raise ChronologyError("No such party or person.")
    if "precision" in data or "date_start" in data:
        dates = _dates({k: data.get(k) for k in DATE_KEYS})
    else:  # same date as the event, as this source gives it (its own wording, if given)
        dates = {k: getattr(event, k) for k in DATE_KEYS}
        dates["date_text"] = (data.get("date_text") or "").strip()
    return EventAccount.objects.create(
        event=event, relation=data.get("relation") or EventAccount.Relation.ORIGINAL, party=party,
        source_text=(data.get("source_text") or "").strip(), wording=(data.get("wording") or "").strip(),
        recorded_on=data.get("recorded_on"), notes=(data.get("notes") or "").strip(),
        proceeding=proceeding if data.get("this_case_only") else None,
        evidence_use=use, anchor=anchor, created_by=user, **dates,
    )


def account_or_404(proceeding: Proceeding, account_id: int) -> EventAccount:
    account = (
        EventAccount.objects.select_related("evidence_use__anchor__version", "anchor__version", "event")
        .filter(id=account_id, event__links__proceeding=proceeding).first()
    )
    if account is None or not View(proceeding).account_visible(account):
        raise ChronologyError("No such account in this proceeding.", 404)
    return account


def add_role(*, event: Event, party_id: int, role: str, note: str = "") -> EventRole:
    party = Party.objects.filter(id=party_id).first()
    if party is None:
        raise ChronologyError("No such party or person.")
    try:
        with transaction.atomic():
            return EventRole.objects.create(event=event, party=party, role=role, note=note.strip())
    except IntegrityError as exc:
        raise ChronologyError("That person already has that role in this event.", 409) from exc


def add_relation(
    *, event: Event, proceeding: Proceeding, user, to_event: int, kind: str, explanation: str = "",
    anchor_id: int | None = None, this_case_only: bool = False,
) -> EventRelation:
    other = visible_events(proceeding).filter(id=to_event).first()
    if other is None:
        raise ChronologyError("No such event in this proceeding.", 404)
    if other.id == event.id:
        raise ChronologyError("An event cannot depend on itself.")
    anchor = None
    if anchor_id:
        from caseorg_core.citations.api import anchor_in_scope

        anchor = anchor_in_scope(proceeding, anchor_id)
    with transaction.atomic():
        rel = EventRelation.objects.create(
            from_event=event, to_event=other, kind=kind, explanation=explanation.strip(),
            proceeding=proceeding if this_case_only else None, created_by=user,
        )
        if anchor is not None:
            RelationSource.objects.create(relation=rel, anchor=anchor, created_by=user)
    return rel


def relation_or_404(proceeding: Proceeding, relation_id: int) -> EventRelation:
    rel = EventRelation.objects.prefetch_related(
        "sources__anchor__version", "sources__evidence_use__anchor__version"
    ).filter(id=relation_id).first()
    if rel is None:
        raise ChronologyError("No such relationship in this proceeding.", 404)
    events = {e.id: e for e in _events_qs().filter(id__in=[rel.from_event_id, rel.to_event_id])}
    view = View(proceeding)
    if not view.event_visible(events[rel.from_event_id]) or not view.relation_visible(rel, events[rel.to_event_id]):
        raise ChronologyError("No such relationship in this proceeding.", 404)
    return rel


# ------------------------------------------------------------------ search provider


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Events linked to this proceeding; account text counts only when the account is visible here."""
    tokens = normalized.split()
    if not tokens:
        return []
    view = View(proceeding)
    hits = []
    # Search only reads the wording and sources of accounts, never the event's
    # participants, tags, other cases or graph of related events.
    accounts = EventAccount.objects.filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding)
    ).select_related("anchor__version", "evidence_use__anchor__version")
    qs = visible_events(proceeding).prefetch_related(
        Prefetch("accounts", queryset=accounts, to_attr="search_accounts")
    )
    for event in qs:
        parts = [event.description]
        for acc in event.search_accounts:
            if view.account_visible(acc):
                parts += [acc.wording, acc.source_text, acc.notes]
        text = normalize_for_search(" ".join(p for p in parts if p))
        if not all(t in text for t in tokens):
            continue
        hits.append({
            "kind": "event",
            "id": event.id,
            "title": f"{event.date_label} · {event.description[:120]}",
            "snippet": event.description[:240],
            "url": f"/c/{proceeding.code}/chronology?event={event.id}",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits


def counts_by_claim(proceeding: Proceeding) -> dict[int, int]:
    """Visible events per claim in this proceeding (claim links never cross proceedings)."""
    out: dict[int, int] = {}
    for claim_id in ClaimEvent.objects.filter(
        claim__proceeding=proceeding, event__links__proceeding=proceeding
    ).values_list("claim_id", flat=True):
        out[claim_id] = out.get(claim_id, 0) + 1
    return out

