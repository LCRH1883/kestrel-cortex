"""Scoped tool dispatchers shared by AI provider adapters and the local stdio MCP server.

Every tool in ``TOOL_DEFINITIONS`` is scoped to one proceeding, returns opaque IDs and bounded
structured outputs, and never exposes arbitrary filesystem paths or raw SQL.

- The case tools (``tool_reads``, ``tool_proposals``) enforce
  ``review.policy.decide(user, proceeding, ..., destination)``.
- The case-law tools (``search_case_law``, ``read_case_law``, ``lookup_citation``,
  ``propose_authority``, ``get_treatment``) live in ``research.ai_tools``: outbound ones need
  A2AJ research and AI case-law search turned on, pass the exfiltration guard, are logged with
  the run, and mark A2AJ text untrusted. ``lookup_citation`` and ``get_treatment`` are offline.
  The AI only proposes authorities; the user accepts or rejects them. Authority notes and
  treatment review notes are never returned.
- The legislation tools (``search_legislation``, ``read_legislation_section``) live in
  ``legislation.ai_tools``: offline reads of the imported federal and provincial Acts and Regulations;
  notes the user wrote on sections are never returned.
- The analysis tools live in ``analysis.ai_tools``.

The case-law, legislation and analysis handlers are registered by their apps with ``register_tools``.

The definitions are in ``tool_definitions``. Import from here.
"""

from __future__ import annotations

import inspect
from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from .tool_definitions import TOOL_DEFINITIONS
from .tool_proposals import (  # noqa: F401
    _make_proposal_response, _tool_propose_argument, _tool_propose_claim, _tool_propose_comment, _tool_propose_draft,
    _tool_propose_event, _tool_propose_evidence_use, _tool_propose_position, _tool_propose_snippet, _tool_propose_tag,
    _tool_propose_task,
)
from .tool_reads import (  # noqa: F401
    MAX_LIST_ITEMS, MAX_PASSAGE_CHARS, _clamp, _passage_number, _tool_get_claim_brief,
    _tool_list_authority_pinpoints, _tool_list_evidence_uses, _tool_open_passage, _tool_resolve_binder_location,
    _tool_search_case,
)


def run_tool(fn):
    """Adapt ``fn(args, *, user, proceeding, run)`` to the handler signature ``dispatch_tool`` calls."""

    def handler(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "",
                provider_name: str = "", model_id: str = "") -> dict[str, Any]:
        run = {"run_id": run_id, "provider_name": provider_name, "model_id": model_id}
        return fn(args, user=user, proceeding=proceeding, run=run)

    return handler


_DISPATCHERS = {
    "search_case": _tool_search_case,
    "open_passage": _tool_open_passage,
    "get_claim_brief": _tool_get_claim_brief,
    "list_evidence_uses": _tool_list_evidence_uses,
    "resolve_binder_location": _tool_resolve_binder_location,
    "list_authority_pinpoints": _tool_list_authority_pinpoints,
    "propose_claim": _tool_propose_claim,
    "propose_position": _tool_propose_position,
    "propose_argument": _tool_propose_argument,
    "propose_evidence_use": _tool_propose_evidence_use,
    "propose_comment": _tool_propose_comment,
    "propose_tag": _tool_propose_tag,
    "propose_draft": _tool_propose_draft,
    "propose_snippet": _tool_propose_snippet,
    "propose_task": _tool_propose_task,
    "propose_event": _tool_propose_event,
}

_DECLARED = list(TOOL_DEFINITIONS)
_REGISTERED: dict[str, dict[str, Any]] = {}


def register_tools(handlers: dict[str, Any], definitions: list[dict[str, Any]] = ()) -> None:
    """Add a product's tools from ``AppConfig.ready()``. Registering a name again replaces it.

    A tool declared above needs only its handler; any other tool brings its definition. A tool without a handler
    is not offered. The list is changed in place because other modules hold it.
    """
    _DISPATCHERS.update(handlers)
    _REGISTERED.update((d["name"], d) for d in definitions)
    TOOL_DEFINITIONS[:] = [d for d in (*_DECLARED, *_REGISTERED.values()) if d["name"] in _DISPATCHERS]


register_tools({})  # until a product registers, offer only the tools handled here


def _accepts_kwarg(handler, name: str) -> bool:
    sig = inspect.signature(handler)
    if name in sig.parameters:
        return True
    return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())


def dispatch_tool(
    name: str,
    arguments: dict[str, Any] | None,
    *,
    user,
    proceeding: Proceeding,
    destination: str = policy.LOCAL_AI,
    run_id: str = "",
    provider_name: str = "",
    model_id: str = "",
    privilege_override=None,
    agent_run=None,
) -> dict[str, Any]:
    handler = _DISPATCHERS.get(name)
    if handler is None:
        return {"error": f"Unknown tool: {name!r}"}
    kwargs: dict[str, Any] = {
        "user": user,
        "proceeding": proceeding,
        "destination": destination,
        "run_id": run_id,
        "provider_name": provider_name,
        "model_id": model_id,
    }
    if _accepts_kwarg(handler, "privilege_override"):
        kwargs["privilege_override"] = privilege_override
    if _accepts_kwarg(handler, "agent_run"):
        kwargs["agent_run"] = agent_run
    return handler(arguments or {}, **kwargs)
