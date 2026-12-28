"""Keep planning-created chronology results behind the same cited source on sync."""

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.planning_proposals import event_anchor_id
from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, UseGrant
from caseorg_core.sync import applier
from caseorg_core.sync.identity import uuid_for

from ..models import GraphSuggestion
from . import timeline_sync

MARKER = "timeline_result_source"
MODELS = (Event, EventAccount, EventLink, EventRelation, RelationSource, ClaimEvent)


def requires_snapshot(fields):
    return False


def _review(obj):
    from . import timeline_discovery

    if isinstance(obj, (EventRelation, RelationSource)):
        relation_id = obj.pk if isinstance(obj, EventRelation) else obj.relation_id
        return GraphSuggestion.objects.filter(
            status=GraphSuggestion.Status.ACCEPTED, accepted_kind="relation", accepted_id=relation_id,
            rule=timeline_discovery.RULE,
        ).first()
    if isinstance(obj, ClaimEvent):
        return GraphSuggestion.objects.filter(
            status=GraphSuggestion.Status.ACCEPTED, accepted_kind="claim_event", accepted_id=obj.pk,
            kind=GraphSuggestion.Kind.CLAIM_EVENT,
        ).first()
    event = obj if isinstance(obj, Event) else obj.event
    if isinstance(obj, EventAccount):
        if not obj.anchor_id:
            return None
        date_review = GraphSuggestion.objects.filter(
            status=GraphSuggestion.Status.ACCEPTED, accepted_kind="account", accepted_id=obj.pk,
            rule=timeline_discovery.RULE,
        ).first()
        if date_review:
            return date_review
    graph = GraphSuggestion.objects.filter(
        status=GraphSuggestion.Status.ACCEPTED, accepted_kind="event", accepted_id=event.pk,
        rule__in=(timeline_sync.RULE, "reported-ledger-credit-v1"),
    ).first()
    if graph:
        return graph if isinstance(obj, Event) or obj.proceeding_id == graph.proceeding_id else None
    return Proposal.objects.filter(
        status=Proposal.Status.ACCEPTED, kind=Proposal.Kind.EVENT,
        created_object_type=Event._meta.label, created_object_id=str(uuid_for(event)),
    ).first()


def prepare(obj, event, export_scope, uuids, change):
    review = _review(obj)
    if review is None:
        return True
    case = review.proceeding
    if not export_scope.cases_in_scope({case.pk})[case.pk]:
        return False
    if isinstance(review, Proposal):
        anchors = list(Anchor.objects.filter(pk=event_anchor_id(review.payload)).select_related("version"))
    else:
        if not timeline_sync.prepare(review, event, export_scope, None, {}):
            return False
        anchors = [citation.anchor for citation in review.citations.select_related("anchor__version").order_by("order")]
    # A reviewed event keeps its original citations, while an account or relation source
    # can follow a later reading. The receiver needs both identities and checks each grant.
    if not anchors or any(anchor is None for anchor in anchors):
        return False
    if isinstance(obj, (EventAccount, RelationSource)) and obj.anchor_id and all(
        obj.anchor_id != anchor.pk for anchor in anchors
    ):
        anchors.append(obj.anchor)
    if len(anchors) > 16 or any(
        not timeline_sync._source(case, anchor, export_scope.user)
        or not export_scope.allowed(Anchor, {anchor.pk}) for anchor in anchors
    ):
        return False
    if uuids is None:
        return True
    case_id = uuids.get(Proceeding, case.pk)
    sources = [uuids.get(Anchor, anchor.pk) for anchor in anchors]
    if not case_id or not all(sources):
        return False
    marker = {"case": case_id, "sources": sources}
    if isinstance(review, GraphSuggestion) and review.rule == timeline_sync.RULE:
        marker["copy"] = review.idempotency_key.split(":")[1]
    change[MARKER] = marker
    return True


def apply_after(change):
    return Anchor if MARKER in change else None


def receive(pk, uid, values, change, users, export_scope):
    marker = change.get(MARKER)
    if marker is None:
        return False
    if not isinstance(marker, dict) or not isinstance(marker.get("sources"), list) or not 1 <= len(marker["sources"]) <= 16:
        raise applier.Alarm([MARKER])
    case = Proceeding.objects.get(pk=timeline_sync._source_uuid(marker.get("case"), Proceeding, "proceeding"))
    if export_scope is not None and not export_scope.cases_in_scope({case.pk})[case.pk]:
        raise applier.Skip("The chronology case is unavailable.")
    if values.get("proceeding_id") not in (None, case.pk):
        raise applier.Alarm(["proceeding"])
    anchors = [Anchor.objects.select_related("version").get(pk=timeline_sync._source_uuid(source, Anchor, "anchor"))
               for source in marker["sources"]]
    if any(not timeline_sync._source(case, anchor, users.actor) for anchor in anchors):
        raise applier.Skip("The chronology source is unavailable in this case.")
    if values.get("anchor_id") and values["anchor_id"] not in {anchor.pk for anchor in anchors}:
        raise applier.Alarm(["anchor"])
    if marker.get("copy"):
        version = anchors[0].version
        copy_id = timeline_sync._source_uuid(marker["copy"], Acquisition, "acquisition")
        copies = scope.visible_acquisitions(case).filter(pk=copy_id, evidence_item=version.evidence_item, blob=version.blob)
        grants = scope.approved_grants(case).filter(acquisition__in=copies, purpose=UseGrant.Purpose.LITIGATION)
        if export_scope is not None:
            grants = grants.select_for_update(of=("self",))
        if not grants.first():
            raise applier.Skip("The chronology copy is unavailable in this case.")
    return False
