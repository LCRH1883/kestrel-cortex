"""Read-only dependency preview. Never store evidence counts on the mapping."""

from collections import defaultdict

from django.db.models import F

from caseorg_core.review import policy
from caseorg_legal.analysis.models import ElementProposition
from caseorg_legal.analysis.services.propositions import visible_propositions
from caseorg_legal.arguments.services import scoped_uses
from caseorg_legal.binders.models import BinderEdition, BinderPlacement

from .models import ParagraphClaimLink, ParagraphFactLink


def _permitted_anchors_by_key(actor, proceeding, uses, key_fn):
    anchors = defaultdict(set)
    decisions = {}
    for use in uses:
        pair = (use.anchor.version_id, use.acquisition_id)
        if pair not in decisions:
            decisions[pair] = policy.decide(
                actor, proceeding, version=use.anchor.version, acquisition=use.acquisition, destination=policy.UI,
            ).allowed
        if decisions[pair]:
            anchors[key_fn(use)].add(use.anchor_id)
    return anchors


def _frozen_editions_for_anchors(proceeding, anchor_ids):
    if not anchor_ids:
        return defaultdict(set), {}
    placements = BinderPlacement.objects.filter(
        anchor_id__in=anchor_ids,
        edition__binder__proceeding=proceeding,
        edition__status=BinderEdition.Status.FROZEN,
        version_id=F("anchor__version_id"),
        leaf__edition_id=F("edition_id"),
    ).select_related("edition__binder").values_list(
        "anchor_id", "edition_id", "edition__binder__title", "edition__number",
    )
    editions = defaultdict(set)
    meta = {}
    for anchor_id, edition_id, binder_title, edition_number in placements:
        editions[anchor_id].add(edition_id)
        meta[edition_id] = {
            "edition_id": edition_id,
            "binder_title": binder_title,
            "edition_number": edition_number,
        }
    return editions, meta


def paragraph_impact(actor, proceeding, paragraph_ids):
    if not paragraph_ids or actor is None:
        return {}
    facts = list(visible_propositions(proceeding).filter(
        paragraph_id__in=paragraph_ids,
    ).order_by("local_id").values_list("pk", "paragraph_id", "local_id"))
    uses = scoped_uses(proceeding, proposition_id__in=[pk for pk, _, _ in facts]).select_related(
        "anchor__version__evidence_item", "acquisition__evidence_item",
    )
    anchors = _permitted_anchors_by_key(actor, proceeding, uses, lambda u: u.proposition_id)
    editions, _ = _frozen_editions_for_anchors(proceeding, set().union(*anchors.values()) if anchors else set())
    result = defaultdict(list)
    for pk, paragraph, local_id in facts:
        pinned = set().union(*(editions[anchor] for anchor in anchors[pk]))
        result[paragraph].append({"fact": local_id, "uses": len(anchors[pk]), "frozen_editions": len(pinned)})
    return dict(result)


def _collect_register_impact(actor, proceeding, paragraphs):
    paragraph_list = [p for p in paragraphs if p is not None]
    if not paragraph_list or actor is None:
        return {}, {}

    anchor_ids = {p.id for p in paragraph_list}
    legacy_to_anchors = defaultdict(set)
    for p in paragraph_list:
        if p.pleading_paragraph_id:
            legacy_to_anchors[p.pleading_paragraph_id].add(p.id)

    vis_props = visible_propositions(proceeding)
    anchor_props = defaultdict(dict)  # anchor_id -> {prop_pk: local_id}

    if legacy_to_anchors:
        for pk, legacy_pid, local_id in vis_props.filter(
            paragraph_id__in=legacy_to_anchors.keys(),
        ).values_list("pk", "paragraph_id", "local_id"):
            for anchor_id in legacy_to_anchors[legacy_pid]:
                anchor_props[anchor_id][pk] = local_id

    for pk, anchor_id, local_id in ParagraphFactLink.objects.filter(
        paragraph_id__in=anchor_ids, proposition__in=vis_props,
    ).values_list("proposition_id", "paragraph_id", "proposition__local_id"):
        anchor_props[anchor_id][pk] = local_id

    claim_links = list(
        ParagraphClaimLink.objects.filter(
            paragraph_id__in=anchor_ids,
            claim__proceeding=proceeding,
        ).select_related("claim").values_list("paragraph_id", "claim_id", "claim__local_id")
    )
    claim_to_anchors = defaultdict(set)
    claim_local_ids = {}
    for anchor_id, claim_id, local_id in claim_links:
        claim_to_anchors[claim_id].add(anchor_id)
        claim_local_ids[claim_id] = local_id

    if claim_to_anchors:
        for claim_id, prop_pk, local_id in ElementProposition.objects.filter(
            claim_id__in=claim_to_anchors.keys(),
            proposition__in=vis_props,
        ).values_list("claim_id", "proposition_id", "proposition__local_id"):
            for anchor_id in claim_to_anchors[claim_id]:
                anchor_props[anchor_id][prop_pk] = local_id

    all_prop_pks = {pk for mapping in anchor_props.values() for pk in mapping}
    prop_anchors = defaultdict(set)
    if all_prop_pks:
        prop_uses = scoped_uses(proceeding, proposition_id__in=all_prop_pks).select_related(
            "anchor__version__evidence_item", "acquisition__evidence_item",
        )
        prop_anchors = _permitted_anchors_by_key(actor, proceeding, prop_uses, lambda u: u.proposition_id)

    claim_anchors = defaultdict(set)
    if claim_to_anchors:
        direct_claim_uses = scoped_uses(
            proceeding, claim_id__in=claim_to_anchors.keys(), proposition__isnull=True,
        ).select_related("anchor__version__evidence_item", "acquisition__evidence_item")
        claim_anchors = _permitted_anchors_by_key(actor, proceeding, direct_claim_uses, lambda u: u.claim_id)

    all_evidence_anchors = set()
    for s in prop_anchors.values():
        all_evidence_anchors.update(s)
    for s in claim_anchors.values():
        all_evidence_anchors.update(s)

    editions, edition_meta = _frozen_editions_for_anchors(proceeding, all_evidence_anchors)

    impact_rows = defaultdict(list)
    frozen_by_anchor = defaultdict(dict)  # anchor_id -> {edition_id: set(fact_local_id)}

    for anchor_id in anchor_ids:
        for prop_pk, local_id in sorted(anchor_props[anchor_id].items(), key=lambda item: item[1]):
            used_anchors = prop_anchors[prop_pk]
            pinned = set().union(*(editions[a] for a in used_anchors)) if used_anchors else set()
            impact_rows[anchor_id].append({
                "fact": local_id,
                "uses": len(used_anchors),
                "frozen_editions": len(pinned),
            })
            for ed_id in pinned:
                frozen_by_anchor[anchor_id].setdefault(ed_id, set()).add(local_id)

        linked_claims = sorted(
            ((cid, claim_local_ids[cid]) for cid, aids in claim_to_anchors.items() if anchor_id in aids),
            key=lambda item: item[1],
        )
        for claim_id, local_id in linked_claims:
            used_anchors = claim_anchors[claim_id]
            if not used_anchors:
                continue
            pinned = set().union(*(editions[a] for a in used_anchors))
            impact_rows[anchor_id].append({
                "fact": local_id,
                "uses": len(used_anchors),
                "frozen_editions": len(pinned),
            })
            for ed_id in pinned:
                frozen_by_anchor[anchor_id].setdefault(ed_id, set()).add(local_id)

    frozen_details = {}
    for anchor_id, ed_map in frozen_by_anchor.items():
        details = []
        for ed_id in sorted(ed_map):
            info = dict(edition_meta[ed_id])
            info["facts"] = sorted(ed_map[ed_id])
            details.append(info)
        if details:
            frozen_details[anchor_id] = details

    return dict(impact_rows), frozen_details


def register_paragraph_impact(actor, proceeding, paragraphs):
    """Read-only, policy-checked impact preview keyed by register ParagraphAnchor.id."""
    impact_rows, _ = _collect_register_impact(actor, proceeding, paragraphs)
    return impact_rows


def affected_frozen_editions(actor, proceeding, paragraphs):
    """Frozen binder editions citing evidence linked to any given register ParagraphAnchor."""
    _, frozen_details = _collect_register_impact(actor, proceeding, paragraphs)
    return frozen_details
