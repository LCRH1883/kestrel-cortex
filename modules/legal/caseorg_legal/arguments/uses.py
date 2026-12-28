"""For ``documents.item_uses``: the claims, facts and arguments a file's passages are linked to."""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from caseorg_core.documents import item_uses

from .models import Argument, ArgumentEvidence
from .services import visible_uses


def claims_and_facts(user, proceeding, versions) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    for link in visible_uses(proceeding, evidence_item_id__in=list(versions)):
        rows = out[link.evidence_item_id]
        if link.claim_id and link.claim.proceeding_id == proceeding.id:
            claim = link.claim
            rows.append(item_uses.use(
                "claim", item_uses.CLAIMS, claim.title,
                f"/c/{proceeding.code}/claims/{quote(claim.local_id, safe='')}",
                record=claim.id, reference=claim.local_id, heading="Allegations"))
        if link.proposition_id and link.proposition.proceeding_id == proceeding.id:
            fact = link.proposition
            rows.append(item_uses.use(
                "proposition", item_uses.CLAIMS, fact.text,
                f"/c/{proceeding.code}/analysis/matrix?proposition={quote(fact.local_id, safe='')}",
                record=fact.id, reference=fact.local_id, heading="Propositions"))
    return out


def arguments(user, proceeding, versions) -> dict[int, list[dict]]:
    items = {link.id: link.evidence_item_id
             for link in visible_uses(proceeding, evidence_item_id__in=list(versions))}
    of_argument: dict[int, set[int]] = defaultdict(set)
    for argument_id, link_id in ArgumentEvidence.objects.filter(evidence_use_id__in=list(items)).values_list(
            "argument_id", "evidence_use_id"):
        of_argument[argument_id].add(items[link_id])
    out: dict[int, list[dict]] = defaultdict(list)
    for argument in Argument.objects.filter(
            proceeding=proceeding, claim__proceeding=proceeding, id__in=list(of_argument)):
        row = item_uses.use(
            "argument", item_uses.WRITING, argument.title,
            f"/c/{proceeding.code}/authorities?tab=arguments&arg={argument.id}", record=argument.id,
            detail=f"Argument · {argument.get_side_display().lower()}", heading="Arguments")
        for item_id in of_argument[argument.id]:
            out[item_id].append(row)
    return out
