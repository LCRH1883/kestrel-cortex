"""Trace reviewed rows through recorded attachment and event-account links."""

from collections import defaultdict

from django.db.models import Q

from caseorg_core.ai.services.scope import is_anchor_allowed
from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, FamilyLink
from caseorg_core.review import policy

PATH_LIMIT = 20
_CHUNK = 100


def recorded_paths(user, proceeding, visible, query, chosen):
    """Only use exact attachment occurrences and the transaction's own account anchor."""
    by_anchor = {row["anchor"]: row for row in chosen}
    if not by_anchor:
        return [], False
    approved = query.order_by().values("anchor_id")
    accounts = EventAccount.objects.filter(
        event__links__proceeding=proceeding,
    ).filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding)).filter(
        Q(anchor_id__in=approved) | Q(evidence_use__anchor_id__in=approved),
    ).select_related("event", "anchor__version", "evidence_use__anchor__version").prefetch_related(
        "event__links",
    ).order_by("pk")
    view = View(proceeding)
    valid = defaultdict(list)
    for account in accounts.iterator(chunk_size=_CHUNK):
        anchor = account.anchor if account.anchor_id else account.evidence_use.anchor
        if (anchor.pk in by_anchor and view.event_visible(account.event) and view.account_visible(account)
                and is_anchor_allowed(user, anchor, proceeding, policy.UI)):
            valid[anchor.version_id].append((account, by_anchor[anchor.pk]))
    if not valid:
        return [], False

    links = FamilyLink.objects.filter(
        role=FamilyLink.Role.ATTACHMENT, child_version_id__in=valid,
        child_acquisition__in=scope.visible_acquisitions(proceeding),
        parent_version__kind=DocumentVersion.Kind.EMAIL, parent_version__in=visible,
    ).select_related("parent_version__evidence_item", "child_version", "child_acquisition").order_by("pk")
    paths = []
    seen = set()
    for link in links.iterator(chunk_size=_CHUNK):
        parent = link.parent_version
        child = link.child_version
        if (child.evidence_item_id != link.child_item_id
                or link.child_acquisition.evidence_item_id != child.evidence_item_id
                or link.child_acquisition.blob_id != child.blob_id
                or not policy.decide(user, proceeding, version=child, acquisition=link.child_acquisition).allowed
                or not policy.decide(user, proceeding, version=parent).allowed):
            continue
        for account, transaction in valid[child.pk]:
            key = (link.pk, transaction["id"], account.event_id)
            if key in seen:
                continue
            if len(paths) >= PATH_LIMIT:
                return paths, True
            seen.add(key)
            paths.append({
                "message": {"source": parent.evidence_item.label, "version": parent.number,
                            "attachment_locator": link.locator},
                "transaction": {key: transaction[key] for key in (
                    "id", "source", "version", "page", "anchor", "position", "date", "amount", "currency",
                )},
                "event": {"id": account.event_id, "account": account.pk},
            })
    return paths, False
