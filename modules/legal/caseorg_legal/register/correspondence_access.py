"""A register copy of an email depends on the exact message that supplied its headers."""

from django.db.models import Q
from django.http import Http404

from caseorg_core.correspondence.services.visibility import messages
from caseorg_core.documents import scope

from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion


def source_items(proceeding):
    # An older manual link may have no parsed message. For parsed mail, use
    # exactly the mailbox rule, also when the item is now filed as evidence.
    return scope.visible_items(proceeding).filter(
        Q(correspondence__isnull=True) | Q(correspondence__in=messages(proceeding))
    )


def source_or_404(proceeding, label):
    item = scope.item_or_404(proceeding, label)
    if not source_items(proceeding).filter(pk=item.pk).exists():
        raise Http404("No such evidence in this proceeding")
    return item


def correspondence_ids(proceeding):
    return (
        set(source_items(proceeding).values_list("pk", flat=True)),
        set(scope.all_visible_versions(proceeding).values_list("pk", flat=True)),
    )


def visible_entries(proceeding):
    return CorrespondenceEntry.objects.filter(proceeding=proceeding).filter(
        Q(source_email__isnull=True) | Q(source_email__in=source_items(proceeding))
    )


def filter_entries(ids):
    """Extra check for a sync batch, even if another case may still read the same item."""
    records = CorrespondenceEntry.objects.filter(pk__in=ids).select_related("proceeding")
    visible = {}
    allowed = set()
    for record in records:
        if record.source_email_id:
            if record.proceeding_id not in visible:
                visible[record.proceeding_id] = set(source_items(record.proceeding).values_list("pk", flat=True))
            if record.source_email_id not in visible[record.proceeding_id]:
                continue
        allowed.add(record.pk)
    return allowed


def filter_versions(ids):
    records = CorrespondenceEntryVersion.objects.filter(pk__in=ids).select_related("entry__proceeding")
    visible = {}
    allowed = set()
    for record in records:
        entry = record.entry
        if entry.source_email_id or record.document_version_id:
            if entry.proceeding_id not in visible:
                visible[entry.proceeding_id] = correspondence_ids(entry.proceeding)
            items, versions = visible[entry.proceeding_id]
            if entry.source_email_id and entry.source_email_id not in items:
                continue
            if record.document_version_id and record.document_version_id not in versions:
                continue
        allowed.add(record.pk)
    return allowed
