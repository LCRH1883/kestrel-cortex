"""The analysis tools as an assistant sees them: names, descriptions and input shapes."""

from __future__ import annotations

from typing import Any

from .services import metrics as metrics_service
from .services import projection as P

NOT_FOUND = "No such record in this proceeding."
MAX_ITEMS = 25
MAX_QUOTE = 1000
MAX_TEXT = 500
MAX_PATH_DEPTH = 4
MAX_PATHS = 5
MAX_PROOF_DEPTH = 3

SUGGESTION_KINDS = [
    "event", "date_assertion", "event_relation", "proposition", "incident_link", "inference", "common_origin",
    "inconsistency", "key_event", "search_term",
]
CITATION_ROLES = ["supports", "challenges", "describes", "context"]

_REF_DESC = (
    "Opaque reference, e.g. {example}. Unknown, foreign and hidden references all return the same not-found error."
)

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_incident_brief",
        "description": (
            "An incident (a named group of events, not an assumed wrong) in this proceeding: date span, member "
            "events by section (before, during, after, competing, undated), participants, related allegations, "
            "cited passages and relations between events. Only material permitted for this destination."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "incident": {"type": "string", "description": _REF_DESC.format(example="incident:INC-1")},
            },
            "required": ["incident"],
        },
    },
    {
        "name": "get_event_context",
        "description": (
            "One event with its permitted accounts (each source's own wording and date), participants, relations "
            "to other events, linked allegations, incidents, propositions about it and the user's priority review."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "event": {"type": "string", "description": _REF_DESC.format(example="event:12")},
            },
            "required": ["event"],
        },
    },
    {
        "name": "get_issue_matrix",
        "description": (
            "Claim-element matrix for one allegation: elements, linked propositions, supporting / contrary / "
            "context evidence with exact passages, reasoning steps, authority pinpoints and coverage gaps. A gap is "
            "a workflow prompt, never proof that something is false."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string", "description": _REF_DESC.format(example="claim:A1")},
                "element": {"type": "string", "description": "Optional element of that claim, e.g. element:7"},
            },
            "required": ["claim"],
        },
    },
    {
        "name": "find_relationship_paths",
        "description": (
            "Shortest recorded connections between two records on the relationship map (events, incidents, "
            "allegations, elements, propositions, evidence uses, passages, parties). A path is a navigation aid: "
            "its length is not a measure of causation or strength."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"type": "string", "description": _REF_DESC.format(example="event:12")},
                "to": {"type": "string", "description": _REF_DESC.format(example="claim:A1")},
                "families": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(P.FAMILIES)},
                    "description": "Relation families to walk (default all)",
                },
                "max_depth": {"type": "integer", "minimum": 1, "maximum": MAX_PATH_DEPTH, "default": MAX_PATH_DEPTH},
                "max_paths": {"type": "integer", "minimum": 1, "maximum": MAX_PATHS, "default": 3},
            },
            "required": ["from", "to"],
        },
    },
    {
        "name": "list_key_event_candidates",
        "description": (
            "Events with raw structural indicators (connections, bridging, issue coverage, independent sources, "
            "dispute, gaps) and the user's own priority review, shown separately. Indicators describe connections in "
            "this projection only; they never measure importance, weight or truth."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string", "description": "Optional allegation filter, e.g. claim:A1"},
                "incident": {"type": "string", "description": "Optional incident filter, e.g. incident:INC-1"},
                "sort": {"type": "string", "enum": list(metrics_service.SORTS), "default": "degree"},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ITEMS, "default": 15},
            },
        },
    },
    {
        "name": "get_argument_proof",
        "description": (
            "Reasoning steps for an argument, an allegation or one step: conclusions, grouped premises, cited "
            "passages, challenges and review prompts. A step is someone's reasoning; a prompt is a reason to look "
            "again, not an outcome. Give exactly one of argument, claim or inference."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "argument": {"type": "string", "description": "e.g. argument:5"},
                "claim": {"type": "string", "description": "e.g. claim:A1"},
                "inference": {"type": "string", "description": "e.g. inference:I3"},
            },
        },
    },
    {
        "name": "compare_source_statements",
        "description": (
            "Two permitted passages side by side with their exact text, document, pages and where this proceeding "
            "uses them. Any difference is for the user to assess; this tool decides nothing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "string", "description": _REF_DESC.format(example="anchor:52")},
                "b": {"type": "string", "description": _REF_DESC.format(example="anchor:53")},
            },
            "required": ["a", "b"],
        },
    },
    {
        "name": "propose_graph_suggestion",
        "description": (
            "Store ONE candidate for the user's review queue (an event, date, relation, proposition, incident link, "
            "reasoning step, common origin, possible inconsistency, key-event candidate or search term). Cite "
            "passages by opaque reference; the server resolves every reference and takes quotes from the passage "
            "itself. Nothing is created or approved until the user accepts it, and accepting is not a finding."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": SUGGESTION_KINDS},
                "payload": {"type": "object", "description": "Kind-specific fields using opaque references"},
                "rationale": {"type": "string", "maxLength": 4000},
                "unresolved_questions": {"type": "array", "items": {"type": "string", "maxLength": 500},
                                         "maxItems": 10},
                "citations": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {
                        "type": "object",
                        "properties": {
                            "ref": {"type": "string", "description": "e.g. anchor:52 or use:8"},
                            "role": {"type": "string", "enum": CITATION_ROLES},
                        },
                        "required": ["ref", "role"],
                    },
                },
                "idempotency_key": {"type": "string", "maxLength": 160},
            },
            "required": ["kind", "payload", "rationale", "citations"],
        },
    },
]
