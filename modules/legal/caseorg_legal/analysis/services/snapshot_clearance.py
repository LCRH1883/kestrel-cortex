"""Recheck source clearance before publishing or serving a frozen analysis snapshot."""

from collections import defaultdict

from caseorg_core.chronology.models import EventAccount, EventRelation
from caseorg_core.citations.models import Anchor
from caseorg_legal.arguments.models import EvidenceUse

from ..models import FactualProposition, GraphSnapshot, InferenceChallenge, PropositionPosition
from . import court_rows
from .propositions import visible_positions
from .snapshots import Ctx, Gate, _reasoning, canonical, sha256


def cleared_data(proceeding, user, audience, data):
    gate = Gate(proceeding, user, audience)
    ids = defaultdict(set)
    revisions = data.get("revisions") if isinstance(data, dict) else None
    records = revisions.get("records") if isinstance(revisions, dict) else None
    if not isinstance(records, list):
        return False
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("kind"), str):
            return False
        if type(record.get("id")) is not int or record["id"] <= 0:
            return False
        ids[record["kind"]].add(record["id"])

    anchors = Anchor.objects.select_related("version__evidence_item").in_bulk(ids["anchor"])
    if anchors.keys() != ids["anchor"] or not all(gate.anchor_ok(anchor) for anchor in anchors.values()):
        return False

    uses = EvidenceUse.objects.select_related(
        "anchor__version__evidence_item", "acquisition__evidence_item",
    ).in_bulk(ids["evidence_use"])
    if uses.keys() != ids["evidence_use"] or not all(gate.source_ok(use=use) for use in uses.values()):
        return False
    accounts = EventAccount.objects.select_related(
        "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
        "evidence_use__acquisition__evidence_item",
    ).in_bulk(ids["event_account"])
    if accounts.keys() != ids["event_account"] or any(
        not gate.source_ok(use=account.evidence_use, anchor=account.anchor) for account in accounts.values()
    ):
        return False

    positions = PropositionPosition.objects.select_related(
        "proposition__proceeding", "anchor__version__evidence_item",
    ).in_bulk(ids["position"])
    if positions.keys() != ids["position"] or any(
        not gate.source_ok(anchor=pos.anchor) or not gate.paragraph_ok(pos.paragraph)
        or not visible_positions(pos.proposition).filter(id=pos.id).exists()
        for pos in positions.values()
    ):
        return False
    props = FactualProposition.objects.in_bulk(ids["proposition"])
    if props.keys() != ids["proposition"] or not all(gate.proposition_ok(prop) for prop in props.values()):
        return False

    if not court_rows.terms_cleared(proceeding, gate, ids["order_term"]):
        return False

    relations = EventRelation.objects.prefetch_related("sources").in_bulk(ids["event_relation"])
    if relations.keys() != ids["event_relation"] or any(
        not gate.source_ok(use=source.evidence_use, anchor=source.anchor)
        for relation in relations.values() for source in relation.sources.all()
    ):
        return False

    challenges = InferenceChallenge.objects.prefetch_related("sources").in_bulk(ids["inference_challenge"])
    if challenges.keys() != ids["inference_challenge"] or any(
        not gate.source_ok(use=challenge.by_use)
        or (challenge.by_proposition_id and not gate.proposition_ok(challenge.by_proposition))
        or any(not gate.source_ok(use=source.evidence_use, anchor=source.anchor) for source in challenge.sources.all())
        for challenge in challenges.values()
    ):
        return False

    if ids["inference_step"]:
        ctx = Ctx(proceeding, user, audience, None, None, None, None)
        _, permitted = _reasoning(ctx)
        if not ids["inference_step"] <= permitted:
            return False

    return True


def still_cleared(snap, user):
    if snap.status != GraphSnapshot.Status.READY:
        return True
    return snap.data_sha256 == sha256(canonical(snap.data)) and cleared_data(
        snap.proceeding, user, snap.audience, snap.data or {},
    )
