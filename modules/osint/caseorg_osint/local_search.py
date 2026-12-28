"""Incremental, local-only saved searches. Store source pointers, never extracts or credentials."""

from functools import partial
from itertools import batched

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .documents import scope
from .models import Investigation, SavedSearch, SearchHit

# Acquisition IDs increase in commit order within an investigation because capture locks it.
# Keep one batch small even if every row of an 8 MiB edition matches.
FILE_BATCH = 32
EDITION_BATCH = 2
SEARCH_BATCH = 4


def personal_searches(inv, user):
    return SavedSearch.objects.filter(investigation=inv, investigation__owner=user, analyst=user)


def visible_hits(inv, user):
    return SearchHit.objects.filter(
        Q(record__isnull=True) | Q(record__dataset_id=F("acquisition_id")),
        search__in=personal_searches(inv, user), acquisition__in=scope.originals(inv, user),
    )


def newest_id(inv, user):
    return scope.originals(inv, user).order_by("-pk").values_list("pk", flat=True).first() or 0


def _state(search, source_id):
    return SearchHit.State.EXISTING if source_id <= search.baseline else SearchHit.State.NEW


def _match_originals(search, inv, user, through):
    rows = scope.search_originals(inv, user, search.query).filter(pk__gt=search.checked_through, pk__lte=through)
    for pk, page, visual, line in rows.order_by("pk").values_list("pk", "match_page", "match_visual", "match_transcript"):
        yield SearchHit(search=search, acquisition_id=pk, page=page,
                        visual_page=None if page else visual, transcript_line=line, state=_state(search, pk))


def notify_readings(inv, user, source, readings):
    """New OCR or speech can match long after the import checkpoint. Preserve existing review decisions."""
    candidates = [(text.casefold(), pointer) for text, pointer in readings]
    if not candidates:
        return
    searches = personal_searches(inv, user).filter(target=SavedSearch.Target.ORIGINALS)
    matches = []
    for search in searches.select_for_update(of=("self",)).order_by("pk"):
        query = search.query.casefold()
        for text, pointer in candidates:
            if query in text:
                if search.active:
                    matches.append(SearchHit(search=search, acquisition=source, state=SearchHit.State.NEW, **pointer))
                elif search.checked_through >= source.pk:
                    # Let a paused search catch up on the new reading when the analyst resumes it.
                    search.checked_through = source.pk - 1
                    search.save(update_fields=["checked_through"])
                break
    SearchHit.objects.bulk_create(matches, ignore_conflicts=True)


def _match_records(search, datasets):
    for dataset in datasets:
        matched = scope.search_records(dataset, search.query).order_by("number")
        for record_id in matched.values_list("pk", flat=True).iterator(chunk_size=500):
            yield SearchHit(search=search, acquisition_id=dataset.pk, record_id=record_id,
                            state=_state(search, dataset.pk))


def check_search(search, inv, user, latest):
    """Caller holds the search lock. Commit the checkpoint and its matches together."""
    through = latest
    if search.target == SavedSearch.Target.RECORDS:
        rows = scope.datasets(inv, user).filter(pk__gt=search.checked_through, pk__lte=latest)
        if search.series:
            rows = rows.filter(acquisition__series=search.series)
        editions = list(rows.order_by("pk")[:EDITION_BATCH + 1])
        if len(editions) > EDITION_BATCH:
            through = editions[EDITION_BATCH - 1].pk
        matches = _match_records(search, editions[:EDITION_BATCH])
    else:
        ids = list(scope.originals(inv, user).filter(pk__gt=search.checked_through, pk__lte=latest)
                   .order_by("pk").values_list("pk", flat=True)[:FILE_BATCH + 1])
        if len(ids) > FILE_BATCH:
            through = ids[FILE_BATCH - 1]
        matches = _match_originals(search, inv, user, through)
    for batch in batched(matches, 500):
        # Rechecking an older edition never undoes an analyst's decision.
        SearchHit.objects.bulk_create(batch, ignore_conflicts=True)
    search.checked_through = through
    search.checked_at = timezone.now()
    search.save(update_fields=["checked_through", "checked_at"])


@transaction.atomic
def check_pending(investigation_id, analyst_id):
    """Recheck the actor at execution time, even for jobs queued before an access change."""
    inv = Investigation.objects.filter(pk=investigation_id, owner_id=analyst_id, owner__is_active=True,
                                       trashed_at__isnull=True).select_related("owner").first()
    if inv is None:
        return False
    user = inv.owner
    latest = newest_id(inv, user)
    pending = personal_searches(inv, user).filter(active=True, checked_through__lt=latest)
    for search in pending.order_by("checked_through", "pk").select_for_update(of=("self",))[:SEARCH_BATCH]:
        check_search(search, inv, user, latest)
    return pending.exists()


def source_returned(inv, user, source_id):
    """Searches skipped this original while it was hidden. Recheck from there."""
    personal_searches(inv, user).filter(checked_through__gte=source_id).update(checked_through=source_id - 1)
    after_import(inv, user)


def check_imports(investigation_id, analyst_id):
    """Django Q entry point. An interrupted job can also be resumed from the investigation."""
    if check_pending(investigation_id, analyst_id):
        _enqueue(investigation_id, analyst_id)


def _enqueue(investigation_id, analyst_id):
    from django_q.tasks import async_task

    async_task("caseorg_osint.local_search.check_imports", investigation_id, analyst_id, save=False)


def after_import(inv, user):
    if personal_searches(inv, user).filter(active=True).exists():
        # A CSV's receipt exists before its rows. Never dispatch until the outer import commits.
        transaction.on_commit(partial(_enqueue, inv.pk, user.pk), robust=True)
