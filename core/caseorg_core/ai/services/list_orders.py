"""AI agents may suggest an order for the evidence list or the chronology; accepted, it is the reviewer's saved view.

A suggestion keeps only the records' portable ids. Names are read again, under the reader's own access, each time it
is shown, and nothing about the records changes: the order lives in a saved view (``documents.view_order``).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event
from caseorg_core.chronology.services import visible_events
from caseorg_core.documents import saved_views as evidence_views, view_order
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.documents.view_models import SavedEvidenceView
from caseorg_core.platform import saved_views
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from . import scope as ai_scope
from .proposals import ProposalError, register_proposal_handler
from .tools import _make_proposal_response, register_tools

OBJECT_TYPE = SavedEvidenceView._meta.label
CAPABILITY = "list-order-proposals-v1"
EVIDENCE, CHRONOLOGY = "evidence", "chronology"
LISTS = (EVIDENCE, CHRONOLOGY)
PAGE = 200
NOT_HERE = "None of these records are on this copy of the case."

_LIST = {"type": "string", "enum": list(LISTS)}
TOOL_DEFINITIONS = [
    {
        "name": "list_rows_to_order",
        "description": f"The rows of the evidence list or the chronology in their ordinary order, {PAGE} at a time, "
                       "with the id propose_list_order takes. Follow next_offset for the rest.",
        "inputSchema": {
            "type": "object",
            "properties": {"list": _LIST, "offset": {"type": "integer", "minimum": 0, "default": 0}},
            "required": ["list"],
        },
    },
    {
        "name": "propose_list_order",
        "description": "Propose an order for the evidence list or the chronology, for human review. Accepting it saves "
                       "a view with that order for the reviewer; the records and their dates and labels do not change. "
                       "Rows you leave out come after those you list.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "list": _LIST,
                "title": {"type": "string", "maxLength": evidence_views.NAME_MAX, "description": "Name for the view"},
                "order": {"type": "array", "items": {"type": "string"}, "minItems": 2,
                          "maxItems": view_order.MAX_ORDER, "description": "Row ids from list_rows_to_order, first "
                                                                           "to last"},
                "rationale": {"type": "string"},
            },
            "required": ["list", "title", "order", "rationale"],
        },
    },
]


def _ordered(name: str) -> view_order.OrderedRows:
    return view_order.EVIDENCE if name == EVIDENCE else saved_views.surface("events").ordered


def _evidence_row(user, proceeding, item: EvidenceItem, destination, privilege_override=None) -> dict[str, Any]:
    allowed = ai_scope.decide_item(user, item, proceeding, destination=destination,
                                   privilege_override=privilege_override).allowed
    if not allowed:
        return {"id": item.label, "withheld": True}
    return {"id": item.label, "title": item.title,
            "date": item.document_date.isoformat() if item.document_date else None}


def _event_rows(user, proceeding, events: list[Event], destination) -> list[dict[str, Any]]:
    """An event is named only when the reader may have every source it rests on."""
    versions = ai_scope.permitted_version_ids(user, proceeding, destination=destination)
    out = []
    for event in events:
        row: dict[str, Any] = {"id": f"event:{event.pk}"}
        anchors = [a.evidence_use.anchor if a.evidence_use_id else a.anchor for a in event.accounts.all()]
        if all(a is None or (a.version_id in versions and not ai_scope.anchor_withheld(a, proceeding, destination))
               for a in anchors):
            row |= {"title": event.description, "date": event.date_label}
        else:
            row["withheld"] = True
        out.append(row)
    return out


def _events(proceeding):
    return visible_events(proceeding).prefetch_related("accounts__anchor__version", "accounts__evidence_use__anchor__version")


def _tool_list(args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_) -> dict:
    name, offset = args.get("list"), args.get("offset") or 0
    if name not in LISTS or type(offset) is not int or offset < 0:
        return {"error": "Choose the evidence or the chronology list.", "status": 400}
    if name == EVIDENCE:
        found = view_order.visible_evidence(proceeding).order_by("label", "pk")
        rows = [_evidence_row(user, proceeding, item, destination, privilege_override)
                for item in found[offset:offset + PAGE]]
    else:
        found = _events(proceeding).filter(archived_at__isnull=True).order_by("date_start", "pk")
        rows = _event_rows(user, proceeding, list(found[offset:offset + PAGE]), destination)
    total = found.count()
    return {"list": name, "total": total, "rows": rows,
            "next_offset": offset + PAGE if offset + PAGE < total else None}


def _refs(name: str, raw) -> list:
    """Row ids as the list itself names them; refuses one it does not know rather than leaving it out in silence."""
    if not isinstance(raw, list) or not all(isinstance(value, str) for value in raw):
        raise ProposalError("List the row ids in their new order.")
    if name == EVIDENCE:
        return raw
    out = []
    for value in raw:
        number = value.removeprefix("event:")
        if not number.isdecimal():
            raise ProposalError(f"“{value[:40]}” is not an event id from list_rows_to_order.")
        out.append(int(number))
    return out


def _tool_propose(args: dict, **ctx) -> dict[str, Any]:
    return _make_proposal_response(kind=Proposal.Kind.LIST_ORDER, title=args.get("title"),
                                   payload={"list": args.get("list"), "order": args.get("order")}, args=args, **ctx)


def _validate(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    name = payload.get("list")
    if name not in LISTS:
        raise ProposalError("Choose the evidence or the chronology list.")
    rows = _ordered(name)
    if "ids" in payload:  # a stored suggestion: records gone since are left out
        found = view_order.resolve(rows, proceeding, [str(value) for value in payload.get("ids") or ()])
        if not found:
            raise ProposalError(NOT_HERE, 409)
        return {"list": name, "ids": list(found)}
    try:
        refs = view_order.clean(_refs(name, payload.get("order")))
    except view_order.OrderError as exc:
        raise ProposalError(str(exc)) from exc
    known = rows.to_pks(proceeding, refs)
    unknown = [str(ref) for ref in refs if ref not in known]
    if unknown:
        raise ProposalError(f"Not in this list: {', '.join(unknown[:5])}. Use the ids from list_rows_to_order.", 404)
    ids = view_order.store(rows, proceeding, refs)
    if len(ids) < 2:
        raise ProposalError("List at least two rows in their new order.")
    return {"list": name, "ids": ids}


def _accept(user, proceeding: Proceeding, payload: dict[str, Any], *, title: str):
    name = payload["list"]
    refs = list(view_order.resolve(_ordered(name), proceeding, payload["ids"]).values())
    definition = {"sort": view_order.CUSTOM, "order": refs}
    title = title.strip()[:evidence_views.NAME_MAX]
    try:
        if name == EVIDENCE:
            view, _ = evidence_views.create_view(user, proceeding, name=title, definition={"side": "all", **definition})
        else:
            view, _ = saved_views.create_view(user, proceeding, "events", title=title, definition=definition)
    except evidence_views.ViewError as exc:
        raise ProposalError(str(exc), exc.status) from exc
    where = "Evidence" if name == EVIDENCE else "Chronology"
    return OBJECT_TYPE, str(uuid_for(view)), {
        "list": name, "name": view.name, "note": f"Saved as your view “{view.name}” in {where}."}


def _render(user, proposal: Proposal, destination: str):
    """(payload, citations, withheld, refusal reason): the order with its records named for this reader."""
    stored, proceeding = proposal.payload or {}, proposal.proceeding
    payload = {"list": stored.get("list"), "ids": stored.get("ids") or []}
    if payload["list"] not in LISTS:
        return payload, [], False, NOT_HERE
    found = view_order.resolve(_ordered(payload["list"]), proceeding, payload["ids"])
    if payload["list"] == EVIDENCE:
        pks = view_order.EVIDENCE.to_pks(proceeding, list(found.values()))
        items = EvidenceItem.objects.in_bulk(pks.values())
        rows = [_evidence_row(user, proceeding, items[pks[ref]], destination) for ref in found.values()]
    else:
        events = _events(proceeding).in_bulk(found.values())
        rows = _event_rows(user, proceeding, [events[pk] for pk in found.values()], destination)
    payload |= {"rows": rows, "missing": len(payload["ids"]) - len(rows)}
    return payload, [], False, "" if rows else NOT_HERE


def _result(proposal: Proposal) -> str:
    """The view on this copy; it belongs to the person who accepted the suggestion."""
    try:
        pk = pk_for_uuid(SavedEvidenceView, UUID(proposal.created_object_id))
    except ValueError:
        return ""
    mine = SavedEvidenceView.objects.filter(pk=pk, owner=proposal.reviewed_by, deleted_at__isnull=True)
    return str(pk) if pk and mine.exists() else ""


def needs_capability(change: dict) -> bool:
    return (change.get("model") == Proposal._meta.label
            and (change.get("fields") or {}).get("kind") == Proposal.Kind.LIST_ORDER)


def register() -> None:
    register_tools({"list_rows_to_order": _tool_list, "propose_list_order": _tool_propose}, TOOL_DEFINITIONS)
    register_proposal_handler(Proposal.Kind.LIST_ORDER, validate=_validate, accept=_accept, wants_title=True,
                              render_review=_render, resolve_review_result=_result)
