"""Which events a report covers: a chronology filter definition, checked, and the rows it selects.

The definition is what the chronology list asks for (``GET /proceedings/<code>/chronology``: claim, party,
party_group, kind) plus the date range, text and tags the facts grid adds. Rows come from the SAME read service
as the list (``chronology.services.timeline`` in strict mode, i.e. only what this proceeding may see), then the
extra filters below. Seam for CF1: when the list API itself takes date, text and tag filters, ``matches`` is the
one place to keep in step with it, so a report's rows always equal the grid's rows for the same view.

A saved view (``view_id``) is one of the user's own chronology views in this proceeding
(``platform.saved_views``, surface "events"); any other id is the generic 404. Its filter rows, search text and
sort are used in place of the filters sent, through the grid's own reading (``timeline(filters=, sort=)`` and the
grid's search over the event text and notes), so the report's rows are the rows the grid shows for that view.
The stored request keeps the view's definition as it was when the report was made.
"""

from __future__ import annotations

from datetime import date, timedelta

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology.models import Event

from .common import AnalysisError

MAX_TEXT = 200
MAX_TAGS = 20
MAX_IDS = 50
EVENTS_SURFACE = "events"


def not_found() -> AnalysisError:
    return AnalysisError("No such record in this proceeding.", 404, "not_found")


def _date(value, label: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise AnalysisError(f"Enter the {label} date as YYYY-MM-DD.") from None


def _ids(value, label: str) -> list[int]:
    if value in (None, "", []):
        return []
    if not isinstance(value, list):
        value = [value]
    out = []
    for v in value[:MAX_IDS]:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            raise AnalysisError(f"{label} filters must be IDs.") from None
    return sorted(set(out))


def saved_view_definition(proceeding: Proceeding, user, view_id) -> dict | None:
    """The user's chronology saved view as {name, filters, q, sort}; None when no view is asked for."""
    if view_id in (None, ""):
        return None
    from caseorg_core.platform import saved_views

    try:
        view_id = int(view_id)
    except (TypeError, ValueError):
        raise not_found() from None
    view = saved_views.live_views(user, proceeding, EVENTS_SURFACE).filter(id=view_id).first() \
        if getattr(user, "id", None) else None
    if view is None:
        raise not_found()
    definition = view.definition or {}
    return {"name": view.name, "filters": list(definition.get("filters") or []), "q": definition.get("q") or "",
            "sort": definition.get("sort") or "date",
            **({"order": list(definition["order"])} if definition.get("order") else {})}


def clean(proceeding: Proceeding, user, raw) -> dict:
    """The stored filter definition. Unknown claims are the generic 404; bad shapes are 400."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise AnalysisError("Send the event filters as an object.")
    view_id = raw.get("view_id")
    from_view = saved_view_definition(proceeding, user, view_id)
    source = {} if from_view is not None else raw
    claim = source.get("claim") or None
    if claim is not None:
        if not isinstance(claim, str) or not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim).exists():
            raise not_found()
    kind = source.get("kind") or None
    if kind is not None and kind not in Event.Kind.values:
        raise AnalysisError("Choose the kind of event from the list.")
    date_from = _date(source.get("date_from"), "start")
    date_to = _date(source.get("date_to"), "end")
    if date_from and date_to and date_from > date_to:
        raise AnalysisError("The start date must not be after the end date.")
    text = source.get("text") or ""
    if not isinstance(text, str):
        raise AnalysisError("The search text must be text.")
    text = " ".join(text.split())[:MAX_TEXT]
    tags = source.get("tags") or []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise AnalysisError("List the tags as text.")
    out = {
        "claim": claim,
        "party": _ids(source.get("party"), "Party"),
        "party_group": _ids(source.get("party_group"), "Group"),
        "kind": kind,
        "date_from": date_from,
        "date_to": date_to,
        "text": text,
        "tags": sorted({t.strip() for t in tags if t.strip()})[:MAX_TAGS],
    }
    if from_view is not None:
        out["view_id"] = int(view_id)
        out["view"] = from_view
    return out


def _own_order(proceeding: Proceeding, stored: list) -> list[int]:
    """Event ids for a view's own order, which is kept as portable ids."""
    from caseorg_core.documents import view_order
    from caseorg_core.platform import saved_views

    return list(view_order.resolve(saved_views.surface(EVENTS_SURFACE).ordered, proceeding, stored).values())


def list_rows(proceeding: Proceeding, filters: dict) -> list[dict]:
    """Event payloads in the chronology list's order: the list API's own read, then the extra filters."""
    from caseorg_core.chronology import services

    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=filters["claim"]).first() \
        if filters.get("claim") else None
    view = filters.get("view") or {}
    own_order = _own_order(proceeding, view["order"]) if view.get("order") else ()
    tl = services.timeline(
        proceeding, claim=claim, party_ids=filters.get("party") or [], group_ids=filters.get("party_group") or [],
        kind=filters.get("kind"), mode="strict", filters=view.get("filters") or [], sort=view.get("sort") or "date",
        own_order=own_order,
    )
    return [e for e in tl["events"] if matches(e, filters)]


def _window(payload: dict) -> tuple[date, date] | None:
    """[lo, hi) of the event's recorded period, or None when undated."""
    if not payload.get("dated") or payload.get("date_start") is None:
        return None
    from .timeline import placement

    place = placement({"precision": payload["precision"], "date_start": payload["date_start"],
                       "date_end": payload.get("date_end"), "range_meaning": payload.get("range_meaning"),
                       "time": None})
    if place["_lo"] is None:
        return None
    return place["_lo"], place["_hi"]


def matches(payload: dict, filters: dict) -> bool:
    """Date range (overlap; undated events stay out of a dated range), text and tags."""
    lo_s, hi_s = filters.get("date_from"), filters.get("date_to")
    if lo_s or hi_s:
        span = _window(payload)
        if span is None:
            return False
        lo_w = date.fromisoformat(lo_s) if lo_s else date.min
        hi_w = date.fromisoformat(hi_s) + timedelta(days=1) if hi_s else date.max
        if not (span[1] > lo_w and span[0] < hi_w):
            return False
    text = (filters.get("text") or "").casefold()
    if text:
        hay = " ".join([payload.get("description") or "", payload.get("date_label") or ""]
                       + [r["party"]["name"] for r in payload.get("roles") or []]).casefold()
        if not all(word in hay for word in text.split()):
            return False
    search = ((filters.get("view") or {}).get("q") or "").strip().casefold()
    if search and search not in f"{payload.get('description') or ''} {payload.get('notes') or ''}".casefold():
        return False  # the grid's search box (chronology/gridModel.ts visibleRows)
    tags = filters.get("tags") or []
    if tags:
        have = {str(t.get("name") if isinstance(t, dict) else t) for t in payload.get("tags") or []}
        if not set(tags) <= have:
            return False
    return True


def undated_left_out(proceeding: Proceeding, filters: dict) -> int:
    """How many undated events a date range leaves out (shown in the app: "9 undated left out")."""
    if not (filters.get("date_from") or filters.get("date_to")):
        return 0
    rest = {**filters, "date_from": None, "date_to": None}
    return sum(1 for e in list_rows(proceeding, rest) if _window(e) is None)


def describe(filters: dict) -> list[str]:
    """Plain words for the filters, printed on the report."""
    if filters.get("view"):
        return [f"Saved view “{filters['view']['name']}”"]
    out = []
    if filters.get("claim"):
        out.append(f"Issue {filters['claim']}")
    if filters.get("kind"):
        out.append(dict(Event.Kind.choices).get(filters["kind"], filters["kind"]) + " events")
    if filters.get("party") or filters.get("party_group"):
        out.append("Chosen people only")
    if filters.get("date_from") or filters.get("date_to"):
        lo = filters.get("date_from") or "the earliest date"
        hi = filters.get("date_to") or "the latest date"
        out.append(f"Dates from {lo} to {hi}")
    if filters.get("text"):
        out.append(f"Matching “{filters['text']}”")
    if filters.get("tags"):
        out.append("Tagged " + ", ".join(filters["tags"]))
    return out or ["All events"]
