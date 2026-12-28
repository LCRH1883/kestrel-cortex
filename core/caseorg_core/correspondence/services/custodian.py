"""Change whose mailbox (the custodian) an email came from, after import.

The custodian decides the email's direction: an email address there tells mail they sent from mail they received
(``ingest.direction_for``). A message archived from a mail account's sent folder stays "sent" whatever the
custodian. Only the Correspondence record changes: the stored email and its readings are never rewritten (the
printable copy keeps the custodian given at import). Each change goes in the activity log.
"""

from __future__ import annotations

from caseorg_core import audit
from caseorg_core.audit import actions

from ..models import Correspondence
from . import sent_folders
from .ingest import direction_for


def set_custodian(corr: Correspondence, custodian: str, *, user, proceeding=None, request=None) -> bool:
    """Save the new custodian and the direction it gives. Returns False when nothing changed."""
    clean = (custodian or "").strip()[:200]
    if clean == corr.custodian:
        return False
    before, before_direction = corr.custodian, corr.direction
    if corr.evidence_item_id in sent_folders.sent_items():
        direction = Correspondence.Direction.OUTGOING
    else:
        direction = direction_for([(p.role, p.address) for p in corr.participants.all()], clean)
    corr.custodian, corr.direction = clean, direction
    corr.save(update_fields=["custodian", "direction"])
    audit.record(user, actions.CORRESPONDENCE_CUSTODIAN, target=corr.evidence_item, proceeding=proceeding,
                 request=request, detail={"from": before, "to": clean,
                                          "direction_from": before_direction, "direction_to": direction})
    return True
