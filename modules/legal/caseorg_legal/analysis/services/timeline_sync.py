"""Portable source and result references for cited chronology reviews."""

from uuid import UUID

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventRelation
from caseorg_core.citations.anchor_match import same_passage
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, UseGrant
from caseorg_core.review import policy
from caseorg_core.sync import applier
from caseorg_core.sync.identity import pk_for_uuid

from ..models import FactualProposition, GraphSuggestion, SuggestionCitation, SuggestionReview

MARKER = "timeline_review"
CAPABILITY = "timeline-review-v1"
RULE = "source-reported-date-v1"
RESULTS = {"event": Event, "account": EventAccount, "relation": EventRelation,
           "claim_event": ClaimEvent, "proposition": FactualProposition}


def portable_review(suggestion):
    return suggestion.rule in (RULE, "reported-ledger-credit-v1") or suggestion.kind == "claim_event"


def requires_snapshot(fields):
    return False


def _source_uuid(value, model, field):
    try:
        uid = UUID(str(value))
    except ValueError as exc:
        raise applier.Alarm([field]) from exc
    pk = pk_for_uuid(model, uid)
    if pk is None:
        raise applier.MissingReference(field, model, uid)
    return pk


def _source(case, anchor, actor):
    return (
        scope.all_visible_versions(case).filter(pk=anchor.version_id).exists()
        and policy.decide(actor, case, version=anchor.version, destination=policy.UI).allowed
        and verify_anchor(anchor)["status"] == "resolved"
    )


def prepare(obj, event, export_scope, uuids, change):
    from . import claim_events, suggestions

    suggestion = obj if isinstance(obj, GraphSuggestion) else obj.suggestion
    if not portable_review(suggestion):
        return True
    actor = export_scope.user
    if not claim_events.available(suggestion, suggestions.ReadContext(suggestion.proceeding, actor)):
        return False
    if uuids is None:
        return True
    anchors = [citation.anchor for citation in suggestion.citations.select_related("anchor__version")]
    if not anchors or any(anchor is None or not _source(suggestion.proceeding, anchor, actor)
                          or not export_scope.allowed(Anchor, {anchor.pk}) for anchor in anchors):
        return False
    sources = [uuids.get(Anchor, anchor.pk) for anchor in anchors]
    if not all(sources):
        return False
    marker = {"sources": sources}
    if isinstance(obj, GraphSuggestion) and obj.accepted_id:
        model = RESULTS.get(obj.accepted_kind)
        identity = uuids.get(model, obj.accepted_id) if model else None
        if not identity or not export_scope.allowed(model, {obj.accepted_id}):
            return False
        marker["result"] = identity
        change["fields"]["accepted_id"] = None
    if isinstance(obj, SuggestionCitation):
        change["fields"]["reference"] = ""
    if isinstance(obj, SuggestionReview):
        changes = dict(change["fields"].get("changes") or {})
        changes.pop("accepted", None)
        change["fields"]["changes"] = changes
    change[MARKER] = marker
    return True


def apply_after(change):
    marker = change.get(MARKER) or {}
    if change.get("model") == GraphSuggestion._meta.label and marker.get("result"):
        return RESULTS.get((change.get("fields") or {}).get("accepted_kind"))


def receive(pk, uid, values, change, users, export_scope):
    marker = change.get(MARKER)
    if marker is None:
        return False
    if not isinstance(marker, dict) or not isinstance(marker.get("sources"), list) or not 1 <= len(marker["sources"]) <= 16:
        raise applier.Alarm([MARKER])
    if change.get("table") == GraphSuggestion._meta.db_table:
        suggestion = GraphSuggestion(**values)
    else:
        suggestion = GraphSuggestion.objects.filter(pk=values.get("suggestion_id")).first()
    if suggestion is None or not portable_review(suggestion):
        raise applier.Alarm([MARKER])
    case = suggestion.proceeding
    anchors = [Anchor.objects.select_related("version").get(pk=_source_uuid(source, Anchor, "anchor"))
               for source in marker["sources"]]
    if any(not _source(case, anchor, users.actor) for anchor in anchors):
        raise applier.Skip("The chronology source is unavailable in this case.")
    if suggestion.rule == RULE:
        try:
            copy_id = _source_uuid(suggestion.idempotency_key.split(":")[1], Acquisition, "acquisition")
        except IndexError as exc:
            raise applier.Alarm(["idempotency_key"]) from exc
        source = anchors[0].version
        copy = scope.visible_acquisitions(case).filter(pk=copy_id, evidence_item=source.evidence_item, blob=source.blob)
        grants = scope.approved_grants(case).filter(acquisition__in=copy, purpose=UseGrant.Purpose.LITIGATION)
        if export_scope is not None:
            grants = grants.select_for_update(of=("self",))
        if not grants.first():
            raise applier.Skip("The chronology copy is unavailable in this case.")
    if change.get("table") == SuggestionCitation._meta.db_table:
        anchor_id = values.get("anchor_id")
        if anchor_id not in {anchor.pk for anchor in anchors}:
            raise applier.Alarm(["anchor"])
        values["reference"] = f"anchor:{anchor_id}"
    if change.get("table") == GraphSuggestion._meta.db_table and suggestion.status == GraphSuggestion.Status.ACCEPTED:
        model = RESULTS.get(suggestion.accepted_kind)
        if not model or not marker.get("result"):
            raise applier.Alarm(["accepted_id"])
        values["accepted_id"] = _source_uuid(marker["result"], model, "accepted_id")
    return False


def local_result(suggestion):
    """Rebuild navigation from local authorized result records, never a synced href."""
    from caseorg_core.chronology.services import View

    case = suggestion.proceeding
    pk = suggestion.accepted_id
    kind = suggestion.accepted_kind
    href = ""
    label = ""
    event = None
    citations = [row for row in suggestion.citations.all() if row.anchor_id]
    if not citations:
        return None
    sources = [c.anchor for c in citations if c.role == "describes"]

    def matches(target):
        return target is not None and any(same_passage(source, target) for source in sources)

    if kind == "event":
        view = View(case)
        accounts = EventAccount.objects.filter(event_id=pk, event__links__proceeding=case).select_related(
            "event", "anchor__run", "evidence_use__anchor__run",
        )
        for account in accounts:
            # Ledger accounts cite the row through an evidence use. A date or header
            # supplied only for context must never identify the result on its own.
            target = account.anchor or (account.evidence_use and account.evidence_use.anchor)
            if view.account_visible(account) and matches(target):
                event = account.event
                break
    elif kind == "account":
        account = EventAccount.objects.filter(pk=pk, event__links__proceeding=case).select_related("event").first()
        if account and View(case).account_visible(account) and matches(account.anchor):
            event = account.event
            label = account.date_label
    elif kind == "claim_event":
        link = ClaimEvent.objects.filter(pk=pk, claim__proceeding=case, event__links__proceeding=case).select_related(
            "event", "claim",
        ).first()
        if link:
            from .claim_events import portable

            if (portable("claim", link.claim) != suggestion.payload.get("claim")
                    or portable("event", link.event) != suggestion.payload.get("event")):
                return None
            event = link.event
            label = f"{link.claim.local_id} · {link.get_role_display()}"
    elif kind == "relation":
        from .common import AnalysisError
        from .relations import relation_or_404

        try:
            relation = relation_or_404(case, pk)
        except AnalysisError:
            return None
        if not any(matches(row.anchor) for row in relation.sources.select_related("anchor__run")):
            return None
        label = relation.get_kind_display()
        href = f"/c/{case.code}/analysis/map?root=event:{relation.from_event_id}&sel=event:{relation.from_event_id}"
    elif kind == "proposition":
        from .propositions import visible_propositions

        proposition = visible_propositions(case).filter(pk=pk, text=suggestion.payload.get("text")).first()
        if proposition:
            label = proposition.local_id
            href = f"/c/{case.code}/analysis/matrix?proposition={proposition.local_id}"
    if event:
        if getattr(event, "archived_at", None):
            return None
        href = f"/c/{case.code}/analysis/timeline?event={event.pk}"
        label = label or event.description[:100]
    return {"kind": kind, "id": pk, "label": label, "href": href} if href else None
