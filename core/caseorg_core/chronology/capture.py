"""Capture from the reader (CF2): prefill a new event from selected text, and the choices the form offers.

Nothing here reads evidence. The text to prefill from is what the person selected in the reader, which the reader
showed them through the scope and policy layer; it is only scanned for date wording and for the case's recorded
names. Every result is a suggestion the person checks before saving.
"""

from __future__ import annotations

import re
import unicodedata

from caseorg_core.ai.services.mention_candidates import MAX_TEXT, find_dates, find_names
from caseorg_core.cases import name_rejections
from caseorg_core.cases.models import Party, Proceeding, ProceedingParty

from . import services
from .models import Event

MAX_PREFILL = 20_000  # a selection, not a document
PRECISIONS = {"day": "day", "month": "month", "day without year": "day"}


def prefill(proceeding: Proceeding, text: str) -> dict:
    """Date wording and known names in a selection.

    dates: every date the wording gives, in source order, each with all its readings; ``date`` and ``precision`` are
    the first reading as the form's starting value, or empty when the wording has no year (the person adds it).
    names: recorded names of this case's people found in the text, with every person the name was recorded for.
    """
    text = unicodedata.normalize("NFC", text or "")[: min(MAX_PREFILL, MAX_TEXT)]
    dates = []
    for m in find_dates(text):
        full = [r for r in m.readings if not r.startswith("--")]
        first = full[0] if full else ""
        dates.append({
            "written": m.written, "start": m.start, "end": m.end, "readings": list(m.readings),
            "ambiguous": m.ambiguous, "precision_label": m.precision,
            "precision": PRECISIONS.get(m.precision, "day") if first else "unknown",
            "date": (first + "-01") if len(first) == 7 else first,
        })
    names = []
    index = name_rejections.dictionary(proceeding).index
    members = {p["id"]: p for p in people(proceeding)}
    for m in find_names(text, index):
        candidates = [members[i] for i in m.candidates if i in members]
        if candidates:
            names.append({"written": m.written, "start": m.start, "end": m.end,
                          "candidates": [{"party_id": c["id"], "name": c["name"]} for c in candidates]})
    return {"dates": dates, "names": names, "things": find_things(proceeding, text)}


def find_things(proceeding: Proceeding, text: str) -> list[dict]:
    """Places and things of this case named in the text by any of their names (whole words, case ignored).

    The longest name wins where names overlap; each written form is listed once with every thing it may be.
    """
    from caseorg_core.cases import things

    forms = sorted(((name, t) for t in things.in_case(proceeding) for name in t.names()),
                   key=lambda f: -len(f[0]))
    taken: list[tuple[int, int]] = []
    found: dict[str, dict] = {}
    for name, thing in forms:
        for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, flags=re.IGNORECASE):
            if any(m.start() < e and s < m.end() for s, e in taken if (s, e) != m.span()):
                continue
            taken.append(m.span())
            entry = found.setdefault(m.group(0).casefold(), {
                "written": m.group(0), "start": m.start(), "end": m.end(), "candidates": []})
            if all(c["thing_id"] != thing.id for c in entry["candidates"]):
                entry["candidates"].append({"thing_id": thing.id, "name": thing.name, "kind": thing.kind})
    return sorted(found.values(), key=lambda f: f["start"])


NEW_NAME_KINDS = ("person", "organization", "place", "object", "document_not_held", "other")


def new_name(proceeding: Proceeding, *, name: str, kind: str, user=None) -> dict:
    """A new person, organisation, place or thing of this case, made from words the person selected and confirmed.

    Returns it as an @ picker option. A person is recorded as mentioned in the case (the product module records
    that); a place or thing is added to the case. Nothing existing is changed.
    """
    from caseorg_core.cases import case_people, things

    name = " ".join((name or "").split())[:200]
    if not name:
        raise services.ChronologyError("Give a name.")
    if kind not in NEW_NAME_KINDS:
        raise services.ChronologyError("Choose a person, organisation, place or thing.")
    if kind in ("person", "organization"):
        try:
            party, _ = case_people.create_mentioned_person(proceeding=proceeding, name=name, user=user,
                                                           note="Named in a passage", kind=kind)
        except case_people.CannotAdd as exc:
            raise services.ChronologyError(str(exc) or "People cannot be added to this case here.") from exc
        return {"kind": party.kind, "id": party.id, "name": party.name, "short_name": party.short_name}
    thing = things.create(proceeding, {"name": name, "kind": kind})
    return thing_option(thing)


def thing_option(thing) -> dict:
    return {"kind": "thing", "id": thing.id, "name": thing.name, "short_name": thing.short_name,
            "thing_kind": thing.kind}


def people(proceeding: Proceeding) -> list[dict]:
    """The case's people and organisations, for the @ picker and the hover panel: name, kind, roles and side.

    Only people of this case are listed. Contact details are fetched per person (``people/<id>?proceeding=``), which
    leaves out addresses for other cases.
    """
    rows = services._party_options(proceeding)
    ids = [r["id"] for r in rows]
    kinds = dict(Party.objects.filter(id__in=ids).values_list("id", "kind"))
    roles: dict[int, list[str]] = {}
    sides: dict[int, tuple[str, str]] = {}
    for pp in ProceedingParty.objects.filter(proceeding=proceeding, party_id__in=ids).exclude(
            status=ProceedingParty.Status.REMOVED).order_by("role", "order"):
        roles.setdefault(pp.party_id, []).append(pp.get_role_display())
        sides.setdefault(pp.party_id, (pp.side, pp.get_side_display()))
    out = []
    for r in rows:
        side, side_label = sides.get(r["id"], ("", ""))
        out.append({
            "id": r["id"], "name": r["name"], "short_name": r["short_name"], "kind": kinds.get(r["id"], "person"),
            "roles": roles.get(r["id"]) or [r["role"]], "side": side, "side_label": side_label,
        })
    return out


def recent_events(proceeding: Proceeding, q: str = "", limit: int = 5) -> list[dict]:
    """Events this case can see, most recently added first, for "Add to existing event"."""
    view = services.View(proceeding)
    qs = services.visible_events(proceeding).distinct().order_by("-created_at", "-id")
    q = (q or "").strip()[:200]
    if q:
        qs = qs.filter(description__icontains=q)
    out = []
    for event in qs[: limit * 4]:  # a few spare, in case some are hidden by scope
        if not view.event_visible(event):
            continue
        out.append(_brief(event))
        if len(out) >= limit:
            break
    return out


def _brief(event: Event) -> dict:
    return {"id": event.id, "description": event.description, "date_label": event.date_label, "kind": event.kind}


def link_things(proceeding: Proceeding, event: Event, entries: list[dict]) -> None:
    """Link places and things named in a new event's wording, each as "mentioned"; only this case's."""
    from caseorg_core.cases import things
    from caseorg_core.cases.thing_models import EventThing

    for thing_id in dict.fromkeys(e["thing_id"] for e in entries):
        try:
            things.link_event(proceeding, event_id=event.id, thing_id=thing_id,
                              involvement=EventThing.Involvement.MENTIONED)
        except things.ThingError as exc:
            raise services.ChronologyError("That place or thing is not part of this case.") from exc


def check_people(proceeding: Proceeding, entries: list[dict]) -> list[dict]:
    """Roles to add to a new event: only this case's people, each person and role once."""
    allowed = {p["id"] for p in services._party_options(proceeding)}
    seen, out = set(), []
    for e in entries:
        key = (e["party_id"], e["role"])
        if e["party_id"] not in allowed:
            raise services.ChronologyError("That person is not part of this case.")
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out
