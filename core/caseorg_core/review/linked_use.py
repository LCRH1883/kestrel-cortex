"""Use evidence from this case in a linked case, through the ordinary assign path.

Only copies this case may see are offered, with the same purpose and audience they are approved for here.
The linked case's scope and policy still decide what it sees: sealing, restrictions and privilege apply as
they do for any assigned copy. Nothing else about the item (uses, notes, tags) is copied.
"""

from caseorg_core.cases.links import linked_ids
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from .services import assign, assign_warnings


class LinkedUseError(ValueError):
    pass


def use_in_linked_case(proceeding: Proceeding, target: Proceeding, labels: list[str], *, user) -> dict:
    if target.id not in linked_ids(proceeding):
        raise LinkedUseError(f"{target.label or target.code} is not linked to this case.")
    visible_here = scope.visible_items(proceeding)
    visible_there = set(scope.visible_items(target).filter(label__in=labels).values_list("label", flat=True))
    used, already, missing, warnings = [], [], [], {}
    for label in dict.fromkeys(labels):
        item = visible_here.filter(label=label).first()
        if item is None:
            missing.append(label)
            continue
        if label in visible_there:
            already.append(label)
            continue
        acquisitions = scope.visible_acquisitions(proceeding).filter(evidence_item=item)
        grants = scope.approved_grants(proceeding).filter(acquisition__in=acquisitions).select_related("acquisition")
        notes: list[str] = []
        for grant in grants:
            assign(
                [grant.acquisition], target, purpose=grant.purpose, audience=grant.audience, user=user,
                basis=f"Also used from linked case {proceeding.label or proceeding.code}",
            )
            notes += [w for w in assign_warnings(grant.acquisition, target) if w not in notes]
        used.append(label)
        if notes:
            warnings[label] = notes
    return {"used": used, "already": already, "missing": missing, "warnings": warnings}
