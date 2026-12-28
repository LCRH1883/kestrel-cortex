"""AI agents may suggest another order for a binder; a person accepts it, which makes a new draft edition.

Registered from ``BindersConfig.ready()`` so ``core/`` never imports ``caseorg_legal.*``. A suggestion keeps only the
edition's portable id, the section ids and a digest of the map. Labels and titles are read again, under the viewer's
own access, each time it is shown.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.proposals import ProposalError, register_proposal_handler
from caseorg_core.ai.services.tools import _make_proposal_response, register_tools
from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from . import ordering
from .models import BinderEdition
from .services import MappingError

OBJECT_TYPE = "binders.BinderEdition"
NOT_HERE = "This binder edition is not on this copy of the case."

TOOL_DEFINITIONS = [
    {
        "name": "list_binder_sections",
        "description": "Without edition_id: the case's binders with their latest edition. With edition_id: that "
                       "edition's sections (one document each, with its cover sheet) in their present order.",
        "inputSchema": {
            "type": "object",
            "properties": {"edition_id": {"type": "integer", "minimum": 1}},
        },
    },
    {
        "name": "propose_binder_order",
        "description": "Propose another order for a binder edition, for human review. Accepting it makes a new draft "
                       "edition; the present one is not changed. List every section id from list_binder_sections "
                       "exactly once. Sections stay in their own volume.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "maxLength": 300},
                "edition_id": {"type": "integer", "minimum": 1},
                "order": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                "tabs": {
                    "type": "string", "enum": [ordering.KEEP_TABS, ordering.TABS_IN_ORDER],
                    "description": "keep: each tab name moves with its documents (default). "
                                   "in_order: tab names are handed out again so they still run in sequence.",
                },
                "rationale": {"type": "string"},
            },
            "required": ["title", "edition_id", "order", "rationale"],
        },
    },
]


def _edition(proceeding: Proceeding, pk) -> BinderEdition | None:
    if type(pk) is not int:
        return None
    return BinderEdition.objects.select_related("binder").filter(pk=pk, binder__proceeding=proceeding).first()


def _edition_for(proceeding: Proceeding, payload: dict[str, Any]) -> BinderEdition | None:
    try:
        return _edition(proceeding, pk_for_uuid(BinderEdition, UUID(str(payload.get("edition") or ""))))
    except ValueError:
        return None


def _rows(user, proceeding, sections, destination, privilege_override=None) -> list[dict[str, Any]]:
    """Each section as the reader may see it: a document they may not use here keeps its place but not its name."""
    allowed: dict[int, bool] = {}
    out = []
    for section in sections:
        first, last, version = section.leaves[0], section.leaves[-1], section.version
        row: dict[str, Any] = {"id": section.key, "volume": section.volume, "tab": section.tab,
                               "first_leaf": first.leaf, "last_leaf": last.leaf, "cover_sheet": section.has_cover}
        if version is not None:
            if version.pk not in allowed:
                allowed[version.pk] = ai_scope.decide_version(
                    user, version, proceeding, destination=destination, privilege_override=privilege_override,
                ).allowed
            if allowed[version.pk]:
                row |= {"label": version.evidence_item.label, "version": version.number,
                        "title": version.evidence_item.title}
            else:
                row["withheld"] = True
        out.append(row)
    return out


def _tool_list(args: dict, *, user, proceeding: Proceeding, destination: str, privilege_override=None, **_) -> dict:
    if args.get("edition_id") is None:
        binders = []
        for binder in proceeding.binders.order_by("title", "id"):
            edition = binder.editions.order_by("-number").first()
            if edition is not None:
                binders.append({"binder": binder.title, "purpose": binder.purpose, "hearing": binder.hearing,
                                "edition_id": edition.pk, "edition": edition.number, "status": edition.status})
        return {"binders": binders, "count": len(binders)}
    edition = _edition(proceeding, args["edition_id"])
    if edition is None:
        return {"error": "That binder edition is not in this case.", "status": 404}
    sections = ordering.sections_of(ordering.read_leaves(edition))
    return {"binder": edition.binder.title, "edition_id": edition.pk, "edition": edition.number,
            "status": edition.status,
            "sections": _rows(user, proceeding, sections, destination, privilege_override)}


def _tool_propose(args: dict, **ctx) -> dict[str, Any]:
    payload = {key: args[key] for key in ("edition_id", "order", "tabs") if key in args}
    return _make_proposal_response(kind=Proposal.Kind.BINDER_ORDER, title=args.get("title"), payload=payload,
                                   args=args, **ctx)


def _validate(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    stored = "edition" in payload
    edition = _edition_for(proceeding, payload) if stored else _edition(proceeding, payload.get("edition_id"))
    if edition is None:
        raise ProposalError(NOT_HERE if stored else "That binder edition is not in this case.", 404)
    leaves = ordering.read_leaves(edition)
    key = ordering.map_key(leaves)
    if stored and payload.get("map") != key:
        raise ProposalError(ordering.CHANGED, 409)
    tabs = payload.get("tabs") or ordering.KEEP_TABS
    try:
        arranged = ordering.arrange(ordering.sections_of(leaves), payload.get("order"), tabs)
    except MappingError as exc:
        raise ProposalError(str(exc), 400) from exc
    identity = uuid_for(edition)
    if identity is None:
        raise ProposalError("Could not identify the binder edition.", 409)
    return {"edition": str(identity), "map": key, "order": [section.key for section, _tab in arranged], "tabs": tabs}


def _accept(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    edition = _edition_for(proceeding, payload)
    if edition is None:
        raise ProposalError(NOT_HERE, 404)
    try:
        made = ordering.new_edition_in_order(edition, payload["order"], tabs=payload["tabs"],
                                             expected_map=payload["map"])
    except MappingError as exc:
        raise ProposalError(str(exc), 409) from exc
    note = f"Made draft edition {made.number} in the new order. Edition {edition.number} is unchanged."
    return OBJECT_TYPE, str(uuid_for(made)), {"label": str(made.number), "note": note}


def _render(user, proposal: Proposal, destination: str):
    """(payload, citations, withheld, refusal reason): the stored order with its documents named for this reader."""
    citations = ai_scope.filter_citations(user, proposal.proceeding, proposal.citations or [], destination=destination)
    payload = {key: value for key, value in (proposal.payload or {}).items() if key != "sections"}
    edition = _edition_for(proposal.proceeding, payload)
    if edition is None:
        return payload, citations, False, NOT_HERE
    payload |= {"binder": edition.binder.title, "edition_number": edition.number}
    leaves = ordering.read_leaves(edition)
    if ordering.map_key(leaves) != payload.get("map"):
        return payload, citations, False, ordering.CHANGED
    sections = ordering.sections_of(leaves)
    try:
        arranged = ordering.arrange(sections, payload.get("order"), payload.get("tabs"))
    except MappingError as exc:
        return payload, citations, False, str(exc)
    was = {section.key: number for number, section in enumerate(sections, 1)}
    rows = _rows(user, proposal.proceeding, [section for section, _tab in arranged], destination)
    payload["sections"] = [
        {**row, "tab": tab, "was_tab": section.tab, "was_position": was[section.key]}
        for row, (section, tab) in zip(rows, arranged)
    ]
    return payload, citations, False, ""


def _result(proposal: Proposal) -> str:
    edition = _edition_for(proposal.proceeding, {"edition": proposal.created_object_id})
    return str(edition.pk) if edition else ""


def register() -> None:
    register_tools({"list_binder_sections": _tool_list, "propose_binder_order": _tool_propose}, TOOL_DEFINITIONS)
    register_proposal_handler(
        Proposal.Kind.BINDER_ORDER, validate=_validate, accept=_accept,
        render_review=_render, resolve_review_result=_result,
    )
