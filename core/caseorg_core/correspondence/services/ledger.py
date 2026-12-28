"""Which stored items each archived message became.

The ledger keeps no foreign key to the item (see MailArchivedMessage). The import's ``request_id`` is on both the
ledger row and the receipt, and stays right when the item is filed or renumbered. An item number does not: numbers
repeat between cases. Only rows from before the ledger kept the id are matched by number, to the oldest such item.

Filing one message in several cases gives each its own copy, with the same bytes. All of them are that message.
"""

from django.db.models import Case, OuterRef, QuerySet, Subquery, When

from caseorg_core.documents.models import Acquisition


def with_message(rows: QuerySet) -> QuerySet:
    """``rows`` with ``message_sha``: the stored message's SHA-256, or null when its receipt is gone."""
    receipts = Acquisition.objects.order_by("evidence_item_id", "id")
    by_id = receipts.filter(request_id=OuterRef("request_id")).values("blob__sha256")[:1]
    by_number = receipts.filter(evidence_item__label=OuterRef("evidence_label")).values("blob__sha256")[:1]
    return rows.annotate(message_sha=Case(When(request_id="", then=Subquery(by_number)), default=Subquery(by_id)))


def held_in(rows: QuerySet, acquisitions: QuerySet) -> QuerySet:
    """``rows`` (with ``message_sha``) whose message is among ``acquisitions``."""
    return with_message(rows).filter(message_sha__in=acquisitions.order_by().values("blob__sha256"))


def item_ids(rows: QuerySet) -> QuerySet:
    """Every item holding one of these messages, in any case or the Inbox."""
    messages = with_message(rows).filter(message_sha__isnull=False).order_by().values("message_sha")
    return Acquisition.objects.filter(blob__sha256__in=messages).order_by().values_list("evidence_item_id", flat=True)


__all__ = ["held_in", "item_ids", "with_message"]
