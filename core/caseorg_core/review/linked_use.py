"""Send (copy) evidence from this case to another case's isolated vault.

Evidence is strictly per-case: sending an item copies its verified bytes into the destination case's
vault, creates a new independently numbered EvidenceItem there, preserves privilege and restrictions,
and records a non-blocking provenance snapshot. Nothing else about the item (uses, notes, tags) is copied.
"""

from caseorg_core.cases.links import linked_ids
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import transfer


class LinkedUseError(ValueError):
    pass


def use_in_linked_case(
    proceeding: Proceeding,
    target: Proceeding,
    labels: list[str],
    *,
    user,
    require_linked: bool = True,
    include_family: bool = False,
    move: bool = False,
    reason: str = "",
    allow_duplicate: bool = False,
) -> dict:
    if require_linked and target.id not in linked_ids(proceeding):
        raise LinkedUseError(f"{target.label or target.code} is not linked to this case.")
    try:
        return transfer.send_to_case(
            proceeding,
            target,
            labels,
            user=user,
            include_family=include_family,
            move=move,
            reason=reason,
            allow_duplicate=allow_duplicate,
        )
    except transfer.TransferError as exc:
        raise LinkedUseError(str(exc)) from exc
