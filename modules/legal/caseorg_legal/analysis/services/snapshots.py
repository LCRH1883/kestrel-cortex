"""Frozen, audience-cleared analysis snapshots.

``build(proceeding, user, request)`` returns ``(data, omitted_count)``: ``data`` is ``SnapshotData`` in
``web/src/features/analysis/exports/types.ts``, i.e. exactly what the export files may carry, and
``omitted_count`` is for the app only.

Order of work (nothing from the client is trusted):

1. ``resolve_scope`` re-checks the scope (claim / incident / argument / saved view) in this proceeding at freeze
   time; anything unknown, foreign or hidden is the generic 404.
2. The rows come from the EXISTING read services, always in ``strict`` mode (only what this proceeding may see):
   ``timeline.build`` (chronology), ``issue_matrix.issue_matrix`` (matrix), ``projection.build`` (relationship),
   ``reasoning_flags.load`` + ``proof._resolve`` (proof and worksheet), ``metrics.key_events`` (key events).
3. ``Gate``: every source a row rests on must pass ``review.policy.decide(..., destination=EXPORT_PRIVATE or
   EXPORT_SHARED)`` on top of the proceeding's own visibility. A record resting on ANY source that fails is left
   out entirely, and so is every record that relies on it (derived reasoning inherits restrictions). It is counted
   as left out only when this case may see a reason: a sealed or withdrawn source is never hinted at.
4. For ``shareable`` the private work product is left out as well: gaps, review prompts, key-event reviews,
   notes and explanations on uses / memberships / roles, saved-view names.
5. Sources are numbered S1… in first-use order with paper locations from the chosen FROZEN binder edition only;
   graph nodes N1…, register rows R1…, chronology rows 1… are numbered after filtering, so nothing in ``data``
   betrays a left-out row.

Nothing here is evidence, an exhibit designation or a finding; node ids are never exhibit labels.
"""

from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone

from django.utils import timezone

from caseorg_core.cases.models import Proceeding

from ..models import GraphSnapshot
from .common import AnalysisError
from .snapshot_sources import (  # noqa: F401
    DIAGRAM_MAX_NODES, EXPORT_MAX, FORMAT, NOT_FOUND, PRECISION_TEXT, QUOTE_LIMIT, SCOPES, _NUM, Ctx, Gate,
    Scope, _accounts_ok, _anchor_of, _clip, _event_accounts, _event_cleared, _natural, _record_event,
    _relation_cleared, _relation_sources, canonical, edition_label, not_found, parse_date, resolve_scope,
    sha256,
)
from .snapshot_maps import _Diagrams, _chronology, _key_events, _matrix, _relationship  # noqa: F401
from .snapshot_proof import (  # noqa: F401
    PROOF_KEY, _challenge_cleared, _challenge_said, _conclusion_text, _proof, _reasoning, _step_pins,
    _worksheet,
)

PRIVATE_ONLY = ("key_events", "worksheet")

NOTICE = {
    "private": "Prepared from the private working analysis for the user's own preparation. "
               "Not evidence, not an exhibit designation and not a finding.",
    "shareable": "Prepared from the working analysis for the court and the parties. "
                 "Not evidence, not an exhibit designation and not a finding.",
}


# ------------------------------------------------------------------ legend


LEGEND = {
    "chronology": [
        {"key": "Date", "label": "Date as recorded",
         "description": "Shown with its recorded precision; a month or year is never turned into a day."},
        {"key": "Dispute", "label": "Disputed / Accounts differ",
         "description": "Disputed: a competing account is recorded. Accounts differ: an account gives another date."},
        {"key": "S1 …", "label": "Source", "description": "See the source index for the passage and paper location."},
    ],
    "matrix": [
        {"key": "Supporting", "label": "Supporting sources", "description": "Passages cited in support."},
        {"key": "Contrary", "label": "Contrary sources", "description": "Passages cited against."},
        {"key": "Qualifying", "label": "Qualifying sources", "description": "Passages giving context."},
        {"key": "S1 / L1", "label": "Source / authority",
         "description": "See the source index and the authority index."},
    ],
    "relationship": [
        {"key": "Box", "label": "Event", "description": "A recorded event, with its date as recorded."},
        {"key": "Rounded box", "label": "Incident", "description": "A group of events described together."},
        {"key": "Ellipse", "label": "Party", "description": "A person or organisation recorded as taking part."},
        {"key": "R1 …", "label": "Register number",
         "description": "Each line carries a number; the register gives the relation and its sources."},
        {"key": "N1 …", "label": "Diagram reference",
         "description": "A number for this diagram only; never an exhibit designation."},
    ],
    "proof": [
        {"key": "Step", "label": "Reasoning step", "description": "Someone's reasoning from premises to a conclusion."},
        {"key": "Challenge", "label": "Challenge", "description": "A recorded challenge to the step."},
        {"key": "S1 / L1", "label": "Source / authority",
         "description": "See the source index and the authority index."},
    ],
    "key_events": [
        {"key": "Priority", "label": "Your review", "description": "The priority you recorded, with your reason."},
        {"key": "Indicators", "label": "Structural indicators",
         "description": "Counts from the recorded links; not a measure of importance."},
    ],
    "worksheet": [
        {"key": "Steps", "label": "Reasoning steps", "description": "Steps recorded for the argument."},
        {"key": "Gaps", "label": "Open points", "description": "Open questions and gaps to work on."},
    ],
}

BUILDERS = {
    "chronology": _chronology,
    "matrix": _matrix,
    "relationship": _relationship,
    "proof": _proof,
    "key_events": _key_events,
    "worksheet": _worksheet,
}


def _filters(ctx: Ctx, kind: str) -> list[str]:
    out = ["Only material this case may see"]
    if ctx.audience == "shareable":
        out.append("Only material cleared for the court and the parties")
    if ctx.date_from or ctx.date_to:
        lo = ctx.date_from.isoformat() if ctx.date_from else "the earliest date"
        hi = ctx.date_to.isoformat() if ctx.date_to else "the latest date"
        out.append(f"Dates from {lo} to {hi} (undated records kept)")
    if ctx.edition is not None:
        out.append(f"Paper locations from {ctx.edition_label}")
    if kind == "relationship":
        out.append(f"Diagrams of at most {DIAGRAM_MAX_NODES} items each")
    return out


def _frozen_iso(frozen_at) -> str:
    if frozen_at is None:
        frozen_at = timezone.now()
    if isinstance(frozen_at, datetime):
        return frozen_at.astimezone(dt_timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return str(frozen_at)


def build(proceeding: Proceeding, user, request: dict, *, frozen_at=None) -> tuple[dict, int]:
    """``(SnapshotData, omitted_count)`` for a cleaned request (see ``export_jobs.clean_request``)."""
    data, ctx = run(proceeding, user, request, frozen_at=frozen_at)
    return data, ctx.omitted_count


def run(proceeding: Proceeding, user, request: dict, *, frozen_at=None) -> tuple[dict, Ctx]:
    """``build``, with what was left out and cited still known by record (``export_check``). Stores nothing."""
    kind = request.get("kind")
    audience = request.get("audience")
    if kind not in BUILDERS:
        raise AnalysisError("Choose what to export.")
    if audience not in ("private", "shareable"):
        raise AnalysisError("Choose the audience.")
    if audience == "shareable" and kind in PRIVATE_ONLY:
        raise AnalysisError("This kind of export is private work product and cannot be shared.")
    scope = resolve_scope(proceeding, user, kind, request.get("scope") or {}, audience=audience)
    date_from = parse_date(request.get("date_from"), "start")
    date_to = parse_date(request.get("date_to"), "end")
    if date_from and date_to and date_from > date_to:
        raise AnalysisError("The start date must not be after the end date.")
    edition = None
    if request.get("binder_edition_id") is not None:
        from caseorg_legal.binders.models import BinderEdition

        edition = BinderEdition.objects.select_related("binder").filter(
            id=request["binder_edition_id"], binder__proceeding=proceeding
        ).first()
        if edition is None:
            raise not_found()
        if not edition.is_frozen:
            raise AnalysisError("Choose a frozen binder edition.")

    ctx = Ctx(proceeding, user, audience, edition, scope, date_from, date_to)
    body = BUILDERS[kind](ctx)
    records = [{"kind": k, "id": i, "revision": rev} for k, i, rev in sorted(ctx.records, key=lambda t: (t[0], t[1]))]
    data = {
        "format": FORMAT,
        "kind": kind,
        "title": _clip(request.get("title") or "", 300) or default_title(kind, scope),
        "audience": audience,
        "proceeding": {"code": proceeding.code, "title": proceeding.title},
        "frozen_at": _frozen_iso(frozen_at),
        "binder_edition": (
            {"label": ctx.edition_label, "frozen_at": _frozen_iso(edition.frozen_at),
             "manifest_sha256": edition.manifest_sha256}
            if edition is not None else None
        ),
        "scope": scope.description,
        "filters": _filters(ctx, kind),
        "revisions": {"inputs_sha256": "", "records": records},
        "legend": LEGEND[kind],
        "notice": NOTICE[audience],
        **body,
        "sources": ctx.sources,
        "authorities": ctx.authorities,
    }
    data["revisions"]["inputs_sha256"] = inputs_sha256(data)
    return data, ctx


def inputs_sha256(data: dict) -> str:
    """Hash of everything the export rests on: content, sources and record revisions (not title or time)."""
    stable = {k: v for k, v in data.items() if k not in ("frozen_at", "title", "revisions")}
    stable["records"] = data["revisions"]["records"]
    return sha256(canonical(stable))


def default_title(kind: str, scope: Scope) -> str:
    return _clip(f"{dict(GraphSnapshot.Kind.choices)[kind]} — {scope.description}", 300)
