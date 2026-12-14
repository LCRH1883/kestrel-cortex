"""Legal elements of a claim: create, edit, remove. Every check is against the claim's own proceeding."""

from __future__ import annotations

from django.db import transaction

from caseorg_core.cases.models import ClaimIssue, Proceeding

from ..models import LegalElement
from .common import AnalysisError, bump, check_revision, party_in, party_payload

EDITABLE = ("label", "description", "order", "jurisdiction", "stage", "template_source", "review_status")


def element_or_404(proceeding: Proceeding, element_id: int) -> LegalElement:
    element = (
        LegalElement.objects.select_related("claim", "burden_party__party")
        .filter(id=element_id, claim__proceeding=proceeding)
        .first()
    )
    if element is None:
        raise AnalysisError("No such element in this proceeding.", 404, "not_found")
    return element


def _check_parent(claim: ClaimIssue, parent_id: int | None, element: LegalElement | None = None):
    if parent_id is None:
        return None
    parent = LegalElement.objects.filter(id=parent_id, claim=claim).first()
    if parent is None:
        raise AnalysisError("The parent element must belong to the same allegation.")
    # Walk up from the new parent: reaching the element itself would make a loop.
    node, seen = parent, set()
    while node is not None and node.id not in seen:
        if element is not None and node.id == element.id:
            raise AnalysisError("An element cannot sit under itself or one of its own sub-elements.")
        seen.add(node.id)
        node = node.parent
    return parent


@transaction.atomic
def create_element(*, claim: ClaimIssue, user, data: dict) -> LegalElement:
    data = dict(data)
    parent = _check_parent(claim, data.pop("parent_id", None))
    burden = party_in(claim.proceeding, data.pop("burden_party_id", None))
    if "order" not in data:
        last = LegalElement.objects.filter(claim=claim, parent=parent).order_by("-order").first()
        data["order"] = (last.order + 1) if last else 0
    fields = {k: v for k, v in data.items() if k in EDITABLE}
    if not (fields.get("label") or "").strip():
        raise AnalysisError("Give the element a label.")
    fields["label"] = fields["label"].strip()
    return LegalElement.objects.create(claim=claim, parent=parent, burden_party=burden, created_by=user, **fields)


@transaction.atomic
def update_element(*, element: LegalElement, data: dict) -> LegalElement:
    element = LegalElement.objects.select_for_update().get(id=element.id)
    data = dict(data)
    check_revision(element, data.pop("revision", None))
    if "parent_id" in data:
        element.parent = _check_parent(element.claim, data.pop("parent_id"), element)
    if "burden_party_id" in data:
        element.burden_party = party_in(element.claim.proceeding, data.pop("burden_party_id"))
    for k, v in data.items():
        if k in EDITABLE:
            setattr(element, k, v.strip() if isinstance(v, str) else v)
    if not element.label:
        raise AnalysisError("Give the element a label.")
    bump(element)
    element.save()
    return element


def element_payload(element: LegalElement) -> dict:
    return {
        "id": element.id,
        "claim": element.claim.local_id,
        "parent_id": element.parent_id,
        "label": element.label,
        "description": element.description,
        "order": element.order,
        "jurisdiction": element.jurisdiction,
        "stage": element.stage,
        "burden_party": party_payload(element.burden_party),
        "template_source": element.template_source,
        "review_status": element.review_status,
        "revision": element.revision,
    }
