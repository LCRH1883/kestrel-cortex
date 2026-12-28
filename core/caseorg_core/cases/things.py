"""Places and things in a case: listing, adding, editing, removing, linking to events, and a thing's profile.

Everything is scoped to one case: a thing is only seen in a case it was added to (``ProceedingThing``), an event is
only linked when the case can see it (its ``EventLink``), and a profile shows only what the case may see:
event sources pass the chronology's visibility rules, and documents come from the case's search scope
(``search.service.Scope``, built on ``documents.scope``), never from the whole store.
"""

from __future__ import annotations

from collections import Counter

from django.db import transaction

from .models import Proceeding
from .thing_models import EventThing, ProceedingThing, Thing, ThingMerge, merged_thing_ids

DOCUMENT_HITS_PER_NAME = 50


class ThingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean_aliases(values) -> list[str]:
    out, seen = [], set()
    for v in values or []:
        v = str(v or "").strip()[:200]
        if v and v.casefold() not in seen:
            seen.add(v.casefold())
            out.append(v)
    return out


# ------------------------------------------------------------------ lookups


def in_case(proceeding: Proceeding):
    """Things in this case, leaving out any merged into another record."""
    return Thing.objects.filter(proceeding_links__proceeding=proceeding).exclude(id__in=merged_thing_ids())


def thing_or_404(proceeding: Proceeding, thing_id: int) -> Thing:
    thing = in_case(proceeding).filter(id=thing_id).first()
    if thing is None:
        raise ThingError("No such place or thing in this case.", 404)
    return thing


def _event_or_404(proceeding: Proceeding, event_id: int):
    from caseorg_core.chronology.models import Event

    event = Event.objects.filter(id=event_id, links__proceeding=proceeding).first()
    if event is None:
        raise ThingError("No such event in this case.", 404)
    return event


def _case_links(proceeding: Proceeding):
    """Event–thing links whose event this case can see."""
    return EventThing.objects.filter(event__links__proceeding=proceeding)


# ------------------------------------------------------------------ payloads


def thing_payload(thing: Thing, *, event_count: int = 0, other_cases: int = 0) -> dict:
    return {
        "id": thing.id, "kind": thing.kind, "kind_label": thing.get_kind_display(), "name": thing.name,
        "short_name": thing.short_name, "aliases": list(thing.aliases or []), "address": thing.address,
        "notes": thing.notes, "event_count": event_count, "other_cases": other_cases,
    }


def listing(proceeding: Proceeding) -> list[dict]:
    things = list(in_case(proceeding))
    ids = [t.id for t in things]
    pairs = set(_case_links(proceeding).filter(thing_id__in=ids).values_list("thing_id", "event_id"))
    events = Counter(thing_id for thing_id, _ in pairs)
    others = Counter(
        ProceedingThing.objects.filter(thing_id__in=ids).exclude(proceeding=proceeding)
        .values_list("thing_id", flat=True)
    )
    return [thing_payload(t, event_count=events[t.id], other_cases=others[t.id]) for t in things]


def one(proceeding: Proceeding, thing: Thing) -> dict:
    return next(p for p in listing(proceeding) if p["id"] == thing.id)


def link_payload(link: EventThing) -> dict:
    return {
        "id": link.id, "involvement": link.involvement, "involvement_label": link.get_involvement_display(),
        "note": link.note, "thing": {"id": link.thing.id, "name": link.thing.name, "kind": link.thing.kind},
    }


def event_things(proceeding: Proceeding, event_id: int) -> list[dict]:
    event = _event_or_404(proceeding, event_id)
    ids = in_case(proceeding).values("id")
    rows = EventThing.objects.filter(event=event, thing_id__in=ids).select_related("thing")
    return [link_payload(r) for r in rows]


# ------------------------------------------------------------------ changes


FIELDS = ("kind", "name", "short_name", "aliases", "address", "notes")


@transaction.atomic
def create(proceeding: Proceeding, data: dict) -> Thing:
    thing = Thing.objects.create(**{k: v for k, v in data.items() if k in FIELDS})
    ProceedingThing.objects.create(proceeding=proceeding, thing=thing)
    return thing


def update(thing: Thing, data: dict) -> Thing:
    for k, v in data.items():
        if k in FIELDS:
            setattr(thing, k, clean_aliases(v) if k == "aliases" else v)
    thing.save()
    return thing


@transaction.atomic
def remove(proceeding: Proceeding, thing: Thing) -> bool:
    """Take a thing out of this case and unlink it from this case's events. The record itself is deleted only when
    no other case has it and no merge record names it. Returns True when it was deleted."""
    _case_links(proceeding).filter(thing=thing).delete()
    ProceedingThing.objects.filter(proceeding=proceeding, thing=thing).delete()
    named = ThingMerge.objects.filter(kept=thing).exists() or ThingMerge.objects.filter(merged=thing).exists()
    if not named and not thing.proceeding_links.exists():
        thing.delete()
        return True
    return False


def link_event(proceeding: Proceeding, *, event_id: int, thing_id: int, involvement: str, note: str = "") -> EventThing:
    event = _event_or_404(proceeding, event_id)
    thing = thing_or_404(proceeding, thing_id)
    link, _ = EventThing.objects.get_or_create(event=event, thing=thing, involvement=involvement,
                                               defaults={"note": note[:300]})
    return link


def unlink_event(proceeding: Proceeding, link_id: int) -> None:
    link = _case_links(proceeding).filter(id=link_id).first()
    if link is None:
        raise ThingError("No such link in this case.", 404)
    link.delete()


# ------------------------------------------------------------------ profile


def profile_events(proceeding: Proceeding, thing: Thing) -> list[dict]:
    """The thing's events in this case, in date order, each with how it is involved and its first visible source."""
    from caseorg_core.chronology import services as chron

    links = list(_case_links(proceeding).filter(thing=thing).distinct())
    by_event: dict[int, list[EventThing]] = {}
    for link in links:
        by_event.setdefault(link.event_id, []).append(link)
    view = chron.View(proceeding)
    out = []
    for event in chron._events_qs().filter(id__in=list(by_event)):
        payload = chron.event_payload(event, [view], view, strict=True)
        if payload is None:
            continue
        source = next((a["source"] for a in payload["accounts"] if a.get("source")), None)
        out.append({
            "id": event.id, "description": payload["description"], "date_label": payload["date_label"],
            "dated": payload["dated"], "date_start": payload["date_start"], "precision": payload["precision"],
            "involvement": [{"id": lk.id, "involvement": lk.involvement,
                             "involvement_label": lk.get_involvement_display(), "note": lk.note}
                            for lk in by_event[event.id]],
            "source": source and {k: source[k] for k in ("label", "version", "where", "anchor_id")},
        })
    out.sort(key=chron.sort_key)
    return out


def profile_documents(proceeding: Proceeding, thing: Thing, events: list[dict] | None = None) -> list[dict]:
    """Evidence in this case that names the thing (any of its names, as written), plus the sources of its events."""
    from caseorg_core.search.service import Scope, passages_literal

    sc = Scope.build(proceeding)
    docs: dict[str, dict] = {}
    for name in thing.names():
        for hit in passages_literal(sc, name)[:DOCUMENT_HITS_PER_NAME]:
            doc = docs.setdefault(hit["label"], {
                "label": hit["label"], "title": hit["title"], "url": hit["url"], "page": hit["page"],
                "excerpt": hit.get("excerpt", ""), "mentions": 0, "names": [], "event_sources": 0,
            })
            doc["mentions"] += 1
            if name not in doc["names"]:
                doc["names"].append(name)
    for ev in events if events is not None else profile_events(proceeding, thing):
        src = ev.get("source")
        if not src:
            continue
        item = next((i for i in sc.items.values() if i.label == src["label"]), None)
        if item is None:
            continue  # the case may not see this file
        doc = docs.setdefault(src["label"], {
            "label": src["label"], "title": item.title, "url": "", "page": None, "excerpt": "",
            "mentions": 0, "names": [], "event_sources": 0,
        })
        doc["event_sources"] += 1
    return sorted(docs.values(), key=lambda d: (-(d["mentions"] + d["event_sources"]), d["label"]))


def profile(proceeding: Proceeding, thing: Thing) -> dict:
    events = profile_events(proceeding, thing)
    return {
        "thing": one(proceeding, thing),
        "events": events,
        "documents": profile_documents(proceeding, thing, events),
        # Testimony depends on who is reading (review policy): the tab reads transcripts/mentions?thing=<id>.
        "testimony": [],
    }
