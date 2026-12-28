"""For ``documents.item_uses``: the message a file is, or the email that delivered it."""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from django.db.models import F, Q

from caseorg_core.documents import item_uses, scope
from caseorg_core.documents.models import FamilyLink

from .models import EmailMessage
from .services.search import mailbox_items


def visible_messages(proceeding):
    """Messages of the case mailbox whose stored email is permitted here."""
    return (
        EmailMessage.objects.filter(
            correspondence__evidence_item__in=mailbox_items(proceeding),
            native_version__in=scope.all_visible_versions(proceeding),
            native_version__evidence_item_id=F("correspondence__evidence_item_id"),
        )
        .select_related("correspondence__evidence_item")
        .order_by("correspondence__evidence_item__label")
    )


def message_use(proceeding, message) -> dict:
    mail = message.correspondence
    source = mail.evidence_item
    return item_uses.use(
        "email", item_uses.CORRESPONDENCE, mail.subject or source.title,
        f"/c/{proceeding.code}/correspondence/{quote(source.label, safe='')}",
        record=message.pk, reference=source.label, detail="Email", heading="Correspondence")


def shown(user, proceeding, versions) -> dict[int, list[dict]]:
    """Both ends must be accessible: the file, and the email it came in."""
    files = item_uses.with_originals(proceeding, versions)
    wanted = item_uses.by_item(files)
    delivered = FamilyLink.objects.filter(
        Q(child_acquisition__isnull=True) | Q(
            child_acquisition__in=scope.visible_acquisitions(proceeding),
            child_acquisition__evidence_item_id=F("child_item_id"),
            child_acquisition__blob_id=F("child_version__blob_id"),
        ),
        child_version_id__in=list(wanted), child_version__evidence_item_id=F("child_item_id"),
    ).values_list("parent_version_id", "child_version_id")
    of_native: dict[int, set[int]] = defaultdict(set)
    for version_id, items in wanted.items():
        of_native[version_id].update(items)
    for parent_id, child_id in list(delivered):
        of_native[parent_id].update(wanted[child_id])
    out: dict[int, list[dict]] = defaultdict(list)
    for message in visible_messages(proceeding).filter(native_version_id__in=list(of_native)):
        row = message_use(proceeding, message)
        for item_id in of_native[message.native_version_id]:
            out[item_id].append(row)
    return out
