"""AI/MCP tools for the analysis workspace.

Registered into ``ai.services.tools`` (TOOL_DEFINITIONS, dispatch_tool) and so exposed to the provider tool loop and
the local stdio MCP server. Handlers take ``(args, *, user, proceeding, destination, run_id="", provider_name="",
model_id="")`` and return bounded JSON (lists of at most 25 rows, quotes of at most 1,000 characters, an explicit
``truncated`` flag).

Two filters apply to every read, in this order:

1. Visibility in the proceeding, exactly as the app computes it (``chronology.services.View``,
   ``arguments.sources.SourceScope``, ``reasoning_flags.load``, the relationship-map projection);
2. the destination: every account, evidence use, passage and citation whose document version is not in
   ``ai.services.scope.permitted_version_ids(user, proceeding, destination)`` is dropped, and so is every derived
   record (relation, reasoning step, challenge, path hop) that rests on a dropped source. Counts, flags, indicators
   and ``truncated`` are recomputed after filtering, so under ``hosted_ai`` privileged, sealed or ungranted material
   leaves no trace. Dropped rows are omitted, never redacted.

References are opaque: ``event:<id>``, ``anchor:<id>``, ``use:<id>``, ``incident:<local id>``, ``claim:<local id>``,
``element:<id>``, ``prop:<local id>``, ``inference:<local id>``, ``argument:<id>``, ``party:<proceeding-party id>``.
Unknown, foreign and hidden references all answer the same generic error.

Nothing returned is a finding: an indicator describes connections, a flag is a prompt to look again, and a
suggestion made with ``propose_graph_suggestion`` is a candidate the user reviews (it never approves anything).
"""

from __future__ import annotations

from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from .services.common import AnalysisError
from .ai_tool_definitions import (  # noqa: F401
    CITATION_ROLES, MAX_ITEMS, MAX_PATHS, MAX_PATH_DEPTH, MAX_PROOF_DEPTH, MAX_QUOTE, MAX_TEXT, NOT_FOUND,
    SUGGESTION_KINDS, TOOL_DEFINITIONS, _REF_DESC,
)
from .ai_tool_shapes import (  # noqa: F401
    _Dest, _NotFound, _anchor_out, _cap, _clamp, _clip, _event_ref, _evidence, _evidence_gaps, _filter_event,
    _not_found, _pages, _permitted_version_ids, _pins_out, _processing, _prop_out, _quote, _ref_value,
    _relation_out, _restrict_projection, _restricted_reasoning, _src_out, _steps_on, _use_out,
)
from .ai_tool_events import _compare, _event_context, _incident_brief, _node_ref, _paths, _to_node  # noqa: F401
from .ai_tool_issues import _issue_matrix, _key_event_rows, _key_events, _proof  # noqa: F401


# ------------------------------------------------------------------ propose_graph_suggestion


def _propose(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "", provider_name: str = "",
             model_id: str = "") -> dict:
    try:
        from .services import suggestions as suggestion_service
    except ImportError:
        return {"error": "Suggestions are not available yet."}
    candidate = {k: args[k] for k in ("kind", "payload", "rationale", "unresolved_questions", "citations",
                                      "idempotency_key") if k in args}
    try:
        suggestion, created = suggestion_service.propose(
            proceeding, user, candidate, origin="ai", provider_name=provider_name, model_id=model_id, run_id=run_id,
            destination=destination,
        )
    except AnalysisError as exc:
        return {"error": str(exc), "code": exc.code}
    return {
        "created": created,
        "suggestion": {"local_id": suggestion.local_id, "status": suggestion.status,
                       "citations_ok": suggestion.citations_ok, "problems": list(suggestion.problems or [])},
        "note": "Stored as a candidate for the user's review. Nothing is created until the user accepts it.",
    }


# ------------------------------------------------------------------ dispatch


def _read_tool(fn):
    def handler(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "",
                provider_name: str = "", model_id: str = "") -> dict[str, Any]:
        if destination not in policy.DESTINATIONS:
            return {"error": "Unknown destination."}
        if not isinstance(args, dict):
            return {"error": "Arguments must be an object."}
        try:
            return fn(args, user=user, proceeding=proceeding, dest=_Dest(user, proceeding, destination))
        except _NotFound:
            return _not_found()

    handler.__name__ = fn.__name__
    return handler


def _propose_tool(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "",
                  provider_name: str = "", model_id: str = "") -> dict[str, Any]:
    if destination not in policy.DESTINATIONS:
        return {"error": "Unknown destination."}
    if not isinstance(args, dict):
        return {"error": "Arguments must be an object."}
    return _propose(args, user=user, proceeding=proceeding, destination=destination, run_id=run_id,
                    provider_name=provider_name, model_id=model_id)


DISPATCHERS: dict[str, Any] = {
    "get_incident_brief": _read_tool(_incident_brief),
    "get_event_context": _read_tool(_event_context),
    "get_issue_matrix": _read_tool(_issue_matrix),
    "find_relationship_paths": _read_tool(_paths),
    "list_key_event_candidates": _read_tool(_key_events),
    "get_argument_proof": _read_tool(_proof),
    "compare_source_statements": _read_tool(_compare),
    "propose_graph_suggestion": _propose_tool,
}

TOOL_NAMES = [t["name"] for t in TOOL_DEFINITIONS]
