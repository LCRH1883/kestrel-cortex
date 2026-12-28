"""The chronology as a grid: filter rows, sort, bulk changes, merge and copy.

Every change works on events this proceeding may see (``services.visible_events``: the event is linked here), and
filters read the event as ``services.event_payload`` shows it here, so accounts and sources outside the case's scope
never count. Merge, archive and bulk changes leave alone any event a filed pleading or a frozen binder edition cites
(``guards``); restoring an archived event is always allowed.

Bulk changes follow ``platform.bulk``: preview, apply, and Undo steps that are themselves ordinary bulk changes.
Merge keeps the first event as the base (it keeps its date and wording), moves the others' accounts to it, adds
their people, issues and tags, appends their notes, and archives them with a pointer to the base, so Undo can put
every one of them back as it was.
"""

from __future__ import annotations

import json
from datetime import date

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.merge_models import merges, resolve
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.documents.view_order import CUSTOM
from caseorg_core.platform import bulk, filter_rows
from caseorg_core.review.models import Tag

from . import guards
from .models import ClaimEvent, Event, EventAccount, EventLink, EventRole, EventTag
from .services import (
    ChronologyError,
    View,
    _events_qs,
    event_payload,
    sort_key,
    visible_events,
)

FIELDS = {
    "issue": "Issues",
    "person": "People",
    "tag": "Tags",
    "kind": "Kind",
    "status": "Status",
    "source": "Sources",
    "notes": "Notes",
    "date": "Date",
}
COLUMNS = ("date", "event", "people", "issues", "sources", "status", "tags", "kind", "notes", "added")
SORTS = ("date", "-date", "added", "-added", "event")
OPS = ("add_tag", "remove_tag", "add_issue", "remove_issue", "add_person", "remove_person", "archive", "restore")


# ------------------------------------------------------------------ reading


def values(e: dict, field: str, code: str) -> list:
    if field == "issue":
        return [c["claim"] for c in e["claims"] if c["case"] == code]
    if field == "person":
        ids = {r["party"]["id"] for r in e["roles"]} | {a["party"]["id"] for a in e["accounts"] if a["party"]}
        return [str(i) for i in sorted(ids)]
    if field == "tag":
        return list(e.get("tags") or [])
    if field == "kind":
        return [e["kind"]]
    if field == "status":
        return ["disputed" if e["disputed"] else "not_disputed"]
    if field == "source":
        return sorted({a["source"]["label"] for a in e["accounts"] if a.get("source")})
    if field == "notes":
        return [e["notes"]] if e.get("notes") else []
    if field == "date":
        return ["dated"] if e["dated"] else []
    return []


def narrow(events: list[dict], code: str, rows: list[dict], *, date_from: date | None = None,
           date_to: date | None = None) -> list[dict]:
    if any(row["field"] == "person" and row.get("values") for row in rows):
        into = merges()  # a saved filter may still name a record merged since
        rows = [{**row, "values": [str(resolve(int(v), into)) if v.isdecimal() else v for v in row["values"]]}
                if row["field"] == "person" and row.get("values") else row for row in rows]
    out = []
    for e in events:
        if date_from or date_to:
            if not e["dated"]:
                continue
            last = e["date_end"] or e["date_start"]
            if (date_from and last < date_from) or (date_to and e["date_start"] > date_to):
                continue
        if filter_rows.passes(lambda f, e=e: values(e, f, code), rows):
            out.append(e)
    return out


def own_order_pks(proceeding: Proceeding, refs: list) -> dict:
    """{event id: event id} for those this case has: the list names an event by its id (``documents.view_order``)."""
    ids = visible_events(proceeding).filter(pk__in=[r for r in refs if isinstance(r, int)])
    return {pk: pk for pk in ids.values_list("pk", flat=True)}


own_order_refs = own_order_pks


def order(events: list[dict], sort: str, own_order=()) -> None:
    """In place. Undated rows stay last in their manual order whatever the date direction. ``own_order`` (event ids,
    for the sort "custom") comes first, then the rest by date."""
    events.sort(key=sort_key)
    if sort == CUSTOM:
        place = {pk: n for n, pk in enumerate(own_order)}
        events.sort(key=lambda e: place.get(e["id"], len(place)))
        return
    if sort == "-date":
        dated = [e for e in events if e["dated"]]
        undated = [e for e in events if not e["dated"]]
        events[:] = list(reversed(dated)) + undated
    elif sort in ("added", "-added"):
        events.sort(key=lambda e: (e["created_at"], e["id"]), reverse=sort == "-added")
    elif sort == "event":
        events.sort(key=lambda e: (e["description"].casefold(), e["id"]))


def clean_query(params) -> dict:
    """The grid's choices from a query string: filters (JSON), archived, sort, from, to."""
    out: dict = {}
    raw = params.get("filters")
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise ChronologyError("The filters could not be read.") from exc
        try:
            out["filters"] = filter_rows.clean(parsed, FIELDS)
        except filter_rows.FilterError as exc:
            raise ChronologyError(str(exc)) from exc
    archived = params.get("archived") or "hide"
    if archived not in ("hide", "include", "only"):
        raise ChronologyError("archived must be hide, include or only.")
    out["archived"] = archived
    sort = params.get("sort") or "date"
    if sort not in SORTS:
        raise ChronologyError("Choose a sort order from the list.")
    out["sort"] = sort
    for key, name in (("from", "date_from"), ("to", "date_to")):
        if params.get(key):
            try:
                out[name] = date.fromisoformat(params[key])
            except ValueError as exc:
                raise ChronologyError("Dates are written as YYYY-MM-DD.") from exc
    return out


# ------------------------------------------------------------------ bulk changes


def _tag(raw, create: bool) -> Tag | None:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name or len(name) > Tag._meta.get_field("name").max_length:
        raise ChronologyError("Type a tag name of at most 60 characters.")
    found = Tag.objects.filter(name__iexact=name).first()
    if found is None and create:
        found = Tag.objects.create(name=name)
    return found


def _claim(proceeding: Proceeding, raw) -> ClaimIssue:
    found = ClaimIssue.objects.filter(proceeding=proceeding, local_id=raw).first() if isinstance(raw, str) else None
    if found is None:
        raise ChronologyError("No such allegation in this case.", 404)
    return found


def _party(raw) -> Party:
    found = Party.objects.filter(id=raw).first() if isinstance(raw, int) and not isinstance(raw, bool) else None
    if found is None:
        raise ChronologyError("No such party or person.", 404)
    return found


def _role(raw, default: str | None) -> str | None:
    if raw in (None, ""):
        return default
    if raw not in EventRole.Role.values:
        raise ChronologyError("Choose a role from the list.")
    return raw


def _ids(events) -> set[int]:
    return {e.pk for e in events}


def _lacking(held):
    """Pending = the events ``held(events)`` (a set of ids, read once) does not include."""
    def pending(events):
        have = held(events) if events else set()
        return [e for e in events if e.pk not in have]
    return pending


def _having(held):
    def pending(events):
        have = held(events) if events else set()
        return [e for e in events if e.pk in have]
    return pending


def _change(user, proceeding: Proceeding, op: str, data: dict) -> bulk.Change:
    now = timezone.now()
    if op in ("add_tag", "remove_tag"):
        tag = _tag(data.get("tag"), create=op == "add_tag")
        name = tag.name if tag else str(data.get("tag")).strip()

        def tagged(events):
            if tag is None:
                return set()
            return set(EventTag.objects.filter(tag=tag, event_id__in=_ids(events)).values_list("event_id", flat=True))

        if op == "add_tag":
            def apply(events):
                EventTag.objects.bulk_create([EventTag(event=e, tag=tag, added_by=user) for e in events])
                return [{"op": "remove_tag", "tag": name, "ids": [e.pk for e in events]}]
            return bulk.Change(_lacking(tagged), apply)

        def apply_remove(events):
            EventTag.objects.filter(tag=tag, event_id__in=_ids(events)).delete()
            return [{"op": "add_tag", "tag": name, "ids": [e.pk for e in events]}]
        return bulk.Change(_having(tagged), apply_remove)

    if op in ("add_issue", "remove_issue"):
        claim = _claim(proceeding, data.get("issue"))
        role = data.get("role") or ClaimEvent.Role.CORE
        if role not in ClaimEvent.Role.values:
            raise ChronologyError("Choose how the event bears on the allegation.")

        def links(events):
            return dict(ClaimEvent.objects.filter(claim=claim, event_id__in=_ids(events)).values_list("event_id", "role"))

        if op == "add_issue":
            def apply_add(events):
                ClaimEvent.objects.bulk_create([ClaimEvent(claim=claim, event=e, role=role) for e in events])
                return [{"op": "remove_issue", "issue": claim.local_id, "ids": [e.pk for e in events]}]
            return bulk.Change(_lacking(lambda ev: set(links(ev))), apply_add)

        def apply_remove_issue(events):
            held = links(events)
            ClaimEvent.objects.filter(claim=claim, event_id__in=_ids(events)).delete()
            by_role: dict[str, list[int]] = {}
            for e in events:
                by_role.setdefault(held[e.pk], []).append(e.pk)
            return [{"op": "add_issue", "issue": claim.local_id, "role": r, "ids": ids} for r, ids in by_role.items()]
        return bulk.Change(_having(lambda ev: set(links(ev))), apply_remove_issue)

    if op in ("add_person", "remove_person"):
        party = _party(data.get("person"))
        role = _role(data.get("role"), EventRole.Role.ACTOR if op == "add_person" else None)
        roles_q = Q(party=party) & (Q(role=role) if role else Q())

        def held(events):
            return EventRole.objects.filter(roles_q, event_id__in=_ids(events))

        if op == "add_person":
            def apply_person(events):
                EventRole.objects.bulk_create([EventRole(event=e, party=party, role=role) for e in events])
                return [{"op": "remove_person", "person": party.pk, "role": role, "ids": [e.pk for e in events]}]
            return bulk.Change(_lacking(lambda ev: set(held(ev).values_list("event_id", flat=True))), apply_person)

        def apply_remove_person(events):
            rows = list(held(events).values_list("event_id", "role", "note"))
            held(events).delete()
            by_role: dict[str, list[int]] = {}
            for event_id, r, _ in rows:
                by_role.setdefault(r, []).append(event_id)
            return [{"op": "add_person", "person": party.pk, "role": r, "ids": ids} for r, ids in by_role.items()]
        return bulk.Change(_having(lambda ev: set(held(ev).values_list("event_id", flat=True))),
                           apply_remove_person)

    if op == "archive":
        def apply_archive(events):
            for e in events:
                e.archived_at = now
                e.save(update_fields=["archived_at", "updated_at"])
            return [{"op": "restore", "ids": [e.pk for e in events]}]
        return bulk.Change(lambda ev: [e for e in ev if e.archived_at is None], apply_archive)

    if op == "restore":
        def apply_restore(events):
            for e in events:
                e.archived_at = None
                e.save(update_fields=["archived_at", "updated_at"])
            return [{"op": "archive", "ids": [e.pk for e in events]}]
        # A merged event comes back only with Undo of its merge, so its accounts return with it.
        return bulk.Change(lambda ev: [e for e in ev if e.archived_at is not None and e.merged_into_id is None],
                           apply_restore)

    raise ChronologyError("Choose a change: add or remove a tag, an issue or a person, archive or restore.")


def _record(user, proceeding: Proceeding, action: str, **detail) -> None:
    """Activity log for grid changes: counts and event ids only, never event wording."""
    audit.record(user, action, proceeding=proceeding, detail=detail)


_OP_ACTION = {"archive": actions.EVENTS_ARCHIVED, "restore": actions.EVENTS_RESTORED}


def bulk_change(user, proceeding: Proceeding, data: dict, *, preview: bool, record: bool = True) -> dict:
    """One change (``op``) to many events (``ids``). ``undo`` in the answer is a list of changes to send back."""
    try:
        ids = bulk.clean_ids(data.get("ids"))
    except bulk.BulkError as exc:
        raise ChronologyError(str(exc), exc.status) from exc
    op = data.get("op")
    if op not in OPS:
        raise ChronologyError("Choose a change: add or remove a tag, an issue or a person, archive or restore.")
    change = _change(user, proceeding, op, data)
    found = {e.pk: e for e in visible_events(proceeding).filter(id__in=ids)}
    locked = {} if op == "restore" else guards.cited(found)
    result = bulk.run(requested=ids, found=found, change=change, preview=preview, locked=locked)
    if record and not preview and result["changed"]:
        _record(user, proceeding, _OP_ACTION.get(op, actions.EVENTS_CHANGED), op=op, count=len(result["changed"]),
                ids=result["changed"], locked=len(result.get("locked") or []))
    return result


def bulk_undo(user, proceeding: Proceeding, steps) -> list[dict]:
    """Apply the Undo steps of an earlier change, as ordinary changes, in one transaction."""
    if not isinstance(steps, list) or not steps or len(steps) > 20 or not all(isinstance(s, dict) for s in steps):
        raise ChronologyError("Nothing to undo.")
    with transaction.atomic():
        results = [bulk_change(user, proceeding, step, preview=False, record=False) for step in steps]
    changed = sorted({i for r in results for i in r["changed"]})
    if changed:
        _record(user, proceeding, actions.EVENTS_CHANGE_UNDONE, ops=[step.get("op") for step in steps],
                count=len(changed), ids=changed)
    return results


# ------------------------------------------------------------------ merge


def _merge_targets(proceeding: Proceeding, raw) -> tuple[Event, list[Event]]:
    try:
        ids = bulk.clean_ids(raw, limit=50)
    except bulk.BulkError as exc:
        raise ChronologyError(str(exc), exc.status) from exc
    if len(ids) < 2:
        raise ChronologyError("Choose at least two events to merge.")
    found = {e.pk: e for e in visible_events(proceeding).filter(id__in=ids).select_for_update()}
    if len(found) != len(ids):
        raise ChronologyError("One of the events is not in this case.", 404)
    archived = [i for i in ids if found[i].archived_at is not None]
    if archived:
        raise ChronologyError("Archived events cannot be merged. Restore them first.", 409)
    _refuse_cited(ids)
    return found[ids[0]], [found[i] for i in ids[1:]]


def _refuse_cited(ids) -> None:
    locked = guards.cited(ids)
    if locked:
        first = min(locked)
        raise ChronologyError(
            f"Can't merge: {locked[first]} (event {first}). Events a court record cites stay as they are.", 409)


@transaction.atomic
def merge(user, proceeding: Proceeding, data: dict, *, preview: bool) -> dict:
    base, others = _merge_targets(proceeding, data.get("ids"))
    other_ids = [e.pk for e in others]
    accounts = list(EventAccount.objects.filter(event_id__in=other_ids).order_by("id"))
    roles = [r for r in EventRole.objects.filter(event_id__in=other_ids).order_by("id")
             if not EventRole.objects.filter(event=base, party_id=r.party_id, role=r.role).exists()]
    claims = [c for c in ClaimEvent.objects.filter(event_id__in=other_ids).order_by("id")
              if not ClaimEvent.objects.filter(event=base, claim_id=c.claim_id).exists()]
    tags = [t for t in EventTag.objects.filter(event_id__in=other_ids).order_by("id")
            if not EventTag.objects.filter(event=base, tag_id=t.tag_id).exists()]
    links = set(EventLink.objects.filter(event_id__in=other_ids).values_list("proceeding_id", flat=True)) - set(
        EventLink.objects.filter(event=base).values_list("proceeding_id", flat=True))
    notes = [e.notes for e in others if e.notes and e.notes not in base.notes]
    summary = {"base": base.pk, "merging": other_ids, "accounts": len(accounts),
               "people": len({(r.party_id, r.role) for r in roles}), "issues": len({c.claim_id for c in claims}),
               "tags": len({t.tag_id for t in tags}), "notes": len(notes)}
    if preview:
        return {"preview": True, **summary}
    undo = {"base": base.pk, "events": other_ids, "accounts": {}, "roles": [], "issues": [], "tags": [], "links": [],
            "notes_before": base.notes}
    for acc in accounts:
        undo["accounts"][str(acc.pk)] = acc.event_id
        acc.event = base
        acc.save(update_fields=["event"])
    seen: set = set()
    for r in roles:
        if (r.party_id, r.role) not in seen:
            seen.add((r.party_id, r.role))
            undo["roles"].append(EventRole.objects.create(event=base, party_id=r.party_id, role=r.role,
                                                          note=r.note).pk)
    seen = set()
    for c in claims:
        if c.claim_id not in seen:
            seen.add(c.claim_id)
            undo["issues"].append(ClaimEvent.objects.create(event=base, claim_id=c.claim_id, role=c.role,
                                                            note=c.note).pk)
    seen = set()
    for t in tags:
        if t.tag_id not in seen:
            seen.add(t.tag_id)
            undo["tags"].append(EventTag.objects.create(event=base, tag_id=t.tag_id, added_by=user).pk)
    for proceeding_id in sorted(links):
        undo["links"].append(EventLink.objects.create(event=base, proceeding_id=proceeding_id).pk)
    if notes:
        base.notes = "\n\n".join([base.notes, *notes]).strip()
        base.save(update_fields=["notes", "updated_at"])
    undo["notes_after"] = base.notes
    now = timezone.now()
    for e in others:
        e.archived_at, e.merged_into = now, base
        e.save(update_fields=["archived_at", "merged_into", "updated_at"])
    _record(user, proceeding, actions.EVENTS_MERGED, base=base.pk, merged=other_ids,
            **{k: summary[k] for k in ("accounts", "people", "issues", "tags", "notes")})
    return {"preview": False, **summary, "undo": undo}


def _int_list(raw) -> list[int]:
    if not isinstance(raw, list) or any(isinstance(v, bool) or not isinstance(v, int) for v in raw):
        raise ChronologyError("The undo record is not valid.")
    return raw


@transaction.atomic
def undo_merge(user, proceeding: Proceeding, undo) -> dict:
    """Put the merged events back. Each row named must still be the one the merge made or moved."""
    if not isinstance(undo, dict):
        raise ChronologyError("The undo record is not valid.")
    base = visible_events(proceeding).filter(id=undo.get("base")).select_for_update().first()
    if base is None:
        raise ChronologyError("No such event in this case.", 404)
    other_ids = _int_list(undo.get("events"))
    others = list(Event.objects.filter(id__in=other_ids, merged_into=base).select_for_update())
    if not other_ids or len(others) != len(other_ids):
        raise ChronologyError("This merge was already undone or changed since.", 409)
    _refuse_cited([base.pk, *other_ids])
    moved = undo.get("accounts") or {}
    if not isinstance(moved, dict):
        raise ChronologyError("The undo record is not valid.")
    for acc in EventAccount.objects.filter(event=base, id__in=[int(k) for k in moved if str(k).isdigit()]):
        back = moved.get(str(acc.pk))
        if back in other_ids:
            acc.event_id = back
            acc.save(update_fields=["event"])
    EventRole.objects.filter(event=base, id__in=_int_list(undo.get("roles") or [])).delete()
    ClaimEvent.objects.filter(event=base, id__in=_int_list(undo.get("issues") or [])).delete()
    EventTag.objects.filter(event=base, id__in=_int_list(undo.get("tags") or [])).delete()
    EventLink.objects.filter(event=base, id__in=_int_list(undo.get("links") or [])).exclude(
        proceeding=proceeding).delete()
    before = undo.get("notes_before")
    if isinstance(before, str) and base.notes == undo.get("notes_after"):
        base.notes = before
        base.save(update_fields=["notes", "updated_at"])
    for e in others:
        e.archived_at, e.merged_into = None, None
        e.save(update_fields=["archived_at", "merged_into", "updated_at"])
    _record(user, proceeding, actions.EVENTS_MERGE_UNDONE, base=base.pk, restored=[e.pk for e in others])
    return {"base": base.pk, "restored": [e.pk for e in others]}


# ------------------------------------------------------------------ copy


@transaction.atomic
def copy_event(user, proceeding: Proceeding, event_id: int) -> Event:
    """A new event with the same wording, date, kind, notes, people, issues here, tags and the accounts this case may
    see (citing the same passages: anchors never change). The copy belongs to this case only."""
    source = _events_qs().filter(id=event_id, links__proceeding=proceeding).first()
    if source is None:
        raise ChronologyError("No such event in this proceeding.", 404)
    view = View(proceeding)
    keep = ("description", "kind", "notes", "precision", "date_start", "date_end", "range_meaning", "time",
            "timezone", "date_text", "date_qualifier", "manual_order")
    copy = Event.objects.create(created_by=user, **{k: getattr(source, k) for k in keep})
    EventLink.objects.create(event=copy, proceeding=proceeding)
    for link in source.claim_links.all():
        if link.claim.proceeding_id == proceeding.id:
            ClaimEvent.objects.create(event=copy, claim=link.claim, role=link.role, note=link.note)
    for r in source.roles.all():
        EventRole.objects.create(event=copy, party=r.party, role=r.role, note=r.note)
    for t in source.event_tags.all():
        EventTag.objects.create(event=copy, tag=t.tag, added_by=user)
    account_keys = ("relation", "party", "source_text", "wording", "recorded_on", "proceeding", "evidence_use",
                    "anchor", "notes", "precision", "date_start", "date_end", "range_meaning", "time", "timezone",
                    "date_text", "date_qualifier", "manual_order")
    for acc in source.accounts.all():
        if view.account_visible(acc):
            EventAccount.objects.create(event=copy, created_by=user, **{k: getattr(acc, k) for k in account_keys})
    _record(user, proceeding, actions.EVENT_COPIED, source=source.pk, copy=copy.pk)
    return copy


def payload_for(proceeding: Proceeding, event: Event) -> dict | None:
    view = View(proceeding)
    fresh = _events_qs().filter(id=event.pk).first()
    return event_payload(fresh, [view], view) if fresh else None
