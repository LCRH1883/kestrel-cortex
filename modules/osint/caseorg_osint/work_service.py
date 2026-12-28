"""Investigation tasks and leads. A restricted citation hides the entire item."""

from django.db.models import Case, Count, Exists, F, OuterRef, Q, When
from django.db.models.functions import Least
from django.shortcuts import get_object_or_404

from .documents import scope
from .relationships import citation_record
from .work_models import WorkItem, WorkItemCitation

ACTIVE_STATUSES = (WorkItem.Status.OPEN, WorkItem.Status.IN_PROGRESS, WorkItem.Status.WAITING)
CLOSED_STATUSES = (WorkItem.Status.DONE, WorkItem.Status.DISMISSED)


def readable_work_items(inv, user):
    from .journal_service import readable_entries

    if not user.is_authenticated:
        return WorkItem.objects.none()
    anchors = scope.source_anchors(inv, user)
    hidden = WorkItemCitation.objects.filter(item_id=OuterRef("pk")).exclude(anchor_id__in=anchors)
    # An item without citations still requires investigation ownership.
    return WorkItem.objects.filter(
        ~Exists(hidden), Q(research_id__isnull=True) | Q(research_id__in=readable_entries(inv, user)),
        investigation=inv, investigation__owner=user,
    )


def _filtered_work(inv, user, fields):
    rows = readable_work_items(inv, user)
    if text := fields.get("q"):
        rows = rows.filter(Q(title__icontains=text) | Q(notes__icontains=text) | Q(next_step__icontains=text))
    if kind := fields.get("kind"):
        rows = rows.filter(kind=kind)
    if priority := fields.get("priority"):
        rows = rows.filter(priority=priority)
    if research := fields.get("research_id"):
        rows = rows.filter(research_id=research)
    status = fields["status"]
    if status == "active":
        rows = rows.filter(status__in=ACTIVE_STATUSES)
    elif status == "closed":
        rows = rows.filter(status__in=CLOSED_STATUSES)
    elif status != "all":
        rows = rows.filter(status=status)
    if due := fields.get("due"):
        today = fields["today"]
        dates = {
            "overdue": Q(due_on__lt=today), "today": Q(due_on=today),
            "upcoming": Q(due_on__gt=today), "follow_up": Q(follow_up_on__lte=today),
            "unscheduled": Q(due_on__isnull=True, follow_up_on__isnull=True),
        }
        rows = rows.filter(dates[due], status__in=ACTIVE_STATUSES)
    if fields.get("original_id") or fields.get("anchor_id"):
        anchors = scope.source_anchors(inv, user)
        if original_id := fields.get("original_id"):
            scope.original(original_id, inv, user)
            anchors = anchors.filter(acquisition_id=original_id)
        if anchor_id := fields.get("anchor_id"):
            get_object_or_404(anchors, pk=anchor_id)
            anchors = anchors.filter(pk=anchor_id)
        refs = WorkItemCitation.objects.filter(item_id=OuterRef("pk"), anchor_id__in=anchors)
        rows = rows.filter(Exists(refs))
    return rows


def work_record(row):
    return {
        "id": row.pk, "title": row.title, "kind": row.kind, "priority": row.priority, "status": row.status,
        "research_id": row.research_id, "research_revision": row.research_revision if row.research_id else None,
        "next_step": row.next_step, "due_on": row.due_on, "follow_up_on": row.follow_up_on,
        "converted_at": row.converted_at, "closed_at": row.closed_at, "created_at": row.created_at,
        "updated_at": row.updated_at, "revision": row.revision,
    }


def work_page(inv, user, fields):
    rows = _filtered_work(inv, user, fields)
    total, size = rows.count(), fields["page_size"]
    page = min(fields["page"], max(1, (total + size - 1) // size))
    start = (page - 1) * size
    rows = rows.defer("notes", "request_id", "creation_fingerprint").annotate(
        citation_count=Count("citations"),
        closed=Case(When(status__in=ACTIVE_STATUSES, then=0), default=1),
        rank=Case(When(priority="high", then=0), When(priority="normal", then=1), default=2),
        next_date=Case(
            When(due_on__isnull=True, then=F("follow_up_on")),
            When(follow_up_on__isnull=True, then=F("due_on")),
            default=Least("due_on", "follow_up_on"),
        ),
    ).order_by("closed", F("closed_at").desc(nulls_last=True),
               F("next_date").asc(nulls_last=True), "rank", "-updated_at", "pk")
    items = [{**work_record(row), "citation_count": row.citation_count} for row in rows[start:start + size]]
    return {"items": items, "page": page, "page_size": size, "total": total}


def verified_citations(inv, user, ids, *, lock=False):
    """Validate every original before disclosing or changing the evidence on a work item."""
    if lock and ids:
        sources = scope.source_anchors(inv, user).filter(pk__in=ids).values("acquisition_id")
        rows = scope.originals(inv, user).filter(pk__in=sources).order_by("pk").select_for_update(of=("self",))
        list(rows.values_list("pk", flat=True))
    checked, catalogs = set(), {}
    return {
        pk: citation_record(scope.verify_anchor(pk, inv, user, verified_originals=checked, archive_catalogs=catalogs))
        for pk in ids
    }


def detail_record(row, refs):
    return {**work_record(row), "notes": row.notes, "citations": refs, "citation_count": len(refs)}


def work_detail(row, inv, user):
    refs = verified_citations(inv, user, row.citations.order_by("anchor_id").values_list("anchor_id", flat=True))
    return detail_record(row, list(refs.values()))


def replace_citations(row, ids):
    existing = set(row.citations.values_list("anchor_id", flat=True))
    row.citations.exclude(anchor_id__in=ids).delete()
    WorkItemCitation.objects.bulk_create(
        [WorkItemCitation(item=row, anchor_id=pk) for pk in ids if pk not in existing]
    )
