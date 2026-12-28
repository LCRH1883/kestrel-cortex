"""Portable, citation-backed proposals for membership in an allegation's chronology."""

from uuid import UUID

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology import services as chronology
from caseorg_core.chronology.models import ClaimEvent, Event, EventLink
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_legal.arguments.models import EvidenceUse

from .common import AnalysisError


def local_pk(kind, ident):
    try:
        uid = UUID(ident)
    except ValueError:
        return None
    return pk_for_uuid({"event": Event, "claim": ClaimIssue}[kind], uid)


def portable(kind, obj):
    uid = uuid_for(obj)
    if not uid:
        raise AnalysisError("This record does not yet have a sync identity.", 409, "reference_changed")
    return f"{kind}:{uid}"


def accept(ctx):
    from .suggestions import Resolver

    resolver = Resolver(ctx.proceeding, ctx.user)
    payload = ctx.payload
    claim = resolver.resolve(payload["claim"], ("claim",))
    event = resolver.resolve(payload["event"], ("event",))
    role = payload["role"]
    if not ctx.citations or not claim or not event or role not in ClaimEvent.Role.values:
        raise AnalysisError("Check the allegation, event, role and sources.", 409, "reference_changed")
    # Serialize the absent-pair case as well as the existing-row case.
    claim = ClaimIssue.objects.select_for_update().filter(pk=claim.obj.pk, proceeding=ctx.proceeding).first()
    membership = EventLink.objects.select_for_update().filter(event=event.obj, proceeding=ctx.proceeding).first()
    if not claim or not membership or claim.status == ClaimIssue.Status.WITHDRAWN:
        raise AnalysisError("The allegation or event changed.", 409, "reference_changed")
    existing = ClaimEvent.objects.select_for_update().filter(claim=claim, event=event.obj).first()
    if existing:
        raise AnalysisError("Already linked. Review any role change on the chronology.", 409, "exists")
    link = chronology.link_claim(event=event.obj, proceeding=ctx.proceeding, claim=claim, role=role, replace=False)
    return ("claim_event", link.pk, f"{claim.local_id} · {link.get_role_display()}",
            f"/c/{ctx.code}/chronology?event={event.obj.pk}")


RULE = "use-membership-v1"


def propose_membership(proceeding, user, use_id, claim, event_id, role):
    from caseorg_core.platform.document_intelligence import Feature, enabled
    from . import link_timeline, suggestions
    from .link_targets import read_claim_targets

    if not enabled(Feature.EVIDENCE_LINKING):
        raise AnalysisError("Evidence matching is disabled.", 503)
    use = link_timeline._source(proceeding, user, use_id, lock=True)
    resolver = suggestions.Resolver(proceeding, user)
    target = resolver.resolve(f"claim:{claim}", ("claim",))
    event = resolver.resolve(f"event:{event_id}", ("event",))
    if not use or not target or not event or not read_claim_targets(
        proceeding, claim_local_id=claim, proposition_local_id=use.proposition.local_id,
    ):
        raise suggestions.not_found()
    key = f"{RULE}:{uuid_for(use)}:{uuid_for(target.obj)}:{uuid_for(event.obj)}"
    sg, _ = suggestions.propose(proceeding, user, {
        "kind": "claim_event", "idempotency_key": key,
        "payload": {"claim": f"claim:{claim}", "event": f"event:{event_id}", "role": role},
        "citations": [{"ref": f"anchor:{use.anchor_id}", "role": "context"}],
        "rationale": "Review the cited passage and the event’s role in this allegation.",
    }, origin="rule", rule=RULE)
    if sg.rule != RULE or not available(sg, suggestions.ReadContext(proceeding, user)):
        raise AnalysisError("The event link is unavailable.", 409, "reference_changed")
    return {"local_id": sg.local_id}


def available(s, ctx, *, lock=False):
    from . import link_timeline, timeline_discovery
    from .link_targets import read_claim_targets

    if s.rule == link_timeline.RULE:
        return bool(link_timeline.source_for(s, ctx.r.user, lock=lock))
    if s.rule == timeline_discovery.RULE:
        return timeline_discovery.available(s, ctx.r.user, lock=lock)
    if s.kind != "claim_event":
        return True
    rows = list(s.citations.all())
    if not rows or not all(ctx.citation_visible(c) for c in rows):
        return False
    try:
        claim = ctx.r.resolve(s.payload["claim"], ("claim",))
        event = ctx.r.resolve(s.payload["event"], ("event",))
        if not claim or not event:
            return False
        if s.rule != RULE:
            return True
        uid = UUID(s.idempotency_key.split(":")[1])
        use = link_timeline._source(s.proceeding, ctx.r.user, pk_for_uuid(EvidenceUse, uid), lock=lock)
        return bool(use and len(rows) == 1 and use.anchor_id == rows[0].anchor_id and
                    s.idempotency_key == f"{RULE}:{uid}:{uuid_for(claim.obj)}:{uuid_for(event.obj)}"
                    and read_claim_targets(s.proceeding, claim_local_id=claim.obj.local_id,
                                           proposition_local_id=use.proposition.local_id))
    except (AnalysisError, KeyError, ValueError, IndexError, TypeError):
        return False
