"""Scope rules for both request tracking reads and replica exports."""

from caseorg_core.sync.export_scope import register_model_scope

from .correspondence_access import correspondence_ids, filter_entries, filter_versions
from .correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from .request_models import CorrespondenceRequest, CorrespondenceRequestActivity, NotARequest

CAPABILITY = "correspondence-asked-by-v1"
HINTS_CAPABILITY = "request-hint-answers-v1"  # an older copy has no table for them


def needs_capability(change: dict) -> bool:
    """An older copy would accept the request without who asked, and does not know the "not a request" activity."""
    fields = change.get("fields") or {}
    if change.get("model") == CorrespondenceRequest._meta.label:
        return bool(fields.get("asked_by"))
    return (change.get("model") == CorrespondenceRequestActivity._meta.label
            and fields.get("kind") == CorrespondenceRequestActivity.Kind.NOT_REQUEST)


def visible_entry(entry, item_ids):
    return not entry.source_email_id or entry.source_email_id in item_ids


def visible_source(record, item_ids, version_ids):
    source = record.source_entry
    version = record.source_version
    if source and (source.proceeding_id != record.origin.proceeding_id or not visible_entry(source, item_ids)):
        return False
    if version and (
        version.entry_id != record.source_entry_id
        or (version.document_version_id and version.document_version_id not in version_ids)
    ):
        return False
    return True


def scope_rows(records, *, with_activity=False):
    visible = {}
    allowed = set()
    for record in records:
        proceeding = record.origin.proceeding
        if proceeding.pk not in visible:
            visible[proceeding.pk] = correspondence_ids(proceeding)
        item_ids, version_ids = visible[proceeding.pk]
        if visible_entry(record.origin, item_ids) and (
            not with_activity or visible_source(record, item_ids, version_ids)
        ):
            allowed.add(record.pk)
    return allowed


def filter_requests(ids):
    return scope_rows(CorrespondenceRequest.objects.filter(pk__in=ids).select_related("origin__proceeding"))


def filter_activities(ids):
    return scope_rows(CorrespondenceRequestActivity.objects.filter(pk__in=ids).select_related(
        "origin__proceeding", "source_entry", "source_version",
    ), with_activity=True)


def filter_not_requests(ids):
    """An answer about a message its case may not see now stays on this copy."""
    rows = NotARequest.objects.filter(pk__in=ids).select_related("proceeding")
    visible = {p: correspondence_ids(p)[0] for p in {row.proceeding for row in rows}}
    return {row.pk for row in rows if row.evidence_item_id in visible[row.proceeding]}


def register_sync_scopes():
    register_model_scope(CorrespondenceEntry._meta.label, ("proceeding",), ("source_email", "promoted_evidence"),
                         filter_entries)
    register_model_scope(
        CorrespondenceEntryVersion._meta.label, ("entry__proceeding",),
        ("entry__source_email", "entry__promoted_evidence", "document_version__evidence_item"), filter_versions,
    )
    register_model_scope(NotARequest._meta.label, ("proceeding",), ("evidence_item",), filter_not_requests)
    case_paths = ("origin__proceeding",)
    origin_items = ("origin__source_email", "origin__promoted_evidence")
    register_model_scope(CorrespondenceRequest._meta.label, case_paths, origin_items, filter_requests)
    register_model_scope(
        CorrespondenceRequestActivity._meta.label,
        case_paths,
        (*origin_items, "source_entry__source_email", "source_entry__promoted_evidence",
         "source_version__document_version__evidence_item"),
        filter_activities,
    )
