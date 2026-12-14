"""Link decisions to the exact reading. Across generations require an identical source row."""

from collections import defaultdict
from itertools import groupby

from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.db.models.fields.json import KeyTextTransform

from caseorg_core.documents import scope

from ..document_models import DocumentJobItem, DocumentRow, TransactionDecision
from .document_layouts import period_gaps, reconciliation


def reviewed_rows(query, proceeding):
    same_location = TransactionDecision.objects.filter(
        proceeding=proceeding, locator=OuterRef("locator"), anchor__version_id=OuterRef("item__version_id"),
        anchor__run__version_id=F("anchor__version_id"),
    )
    exact = Q(fingerprint=OuterRef("fingerprint"), anchor__run_id=OuterRef("item__run_id"))
    # Earlier readings never substitute a quote from another version. Compare all source cells and block text.
    earlier = (Q(key=OuterRef("source_key"), hash=OuterRef("item__source_hash"))
               & ~Q(key="") & ~Q(anchor__run_id=OuterRef("item__run_id")))
    decisions = same_location.annotate(key=KeyTextTransform("source_key", "provenance"),
                                       hash=KeyTextTransform("source_hash", "provenance")).filter(exact | earlier)
    return query.annotate(decision_id=Subquery(decisions.order_by("id").values("pk")[:1]),
                          seen_before=Exists(same_location))


def completed_rows(job):
    return reviewed_rows(DocumentRow.objects.filter(
        item__job=job, item__state="completed", block__run_id=F("item__run_id"),
    ), job.proceeding)


def review_progress(job, items):
    progress = {i.pk: {"total": 0, "reviewed": 0} for i in items if i.state == "completed"}
    counts = completed_rows(job).filter(item_id__in=progress.keys()).values("item_id").annotate(
        total=Count("pk"), reviewed=Count("decision_id"),
    )
    for row in counts:
        progress[row["item_id"]] = {"total": row["total"], "reviewed": row["reviewed"]}
    return progress


def balances_for(job, items, progress):
    # A job contains at most one item per version. Keep each decision unique even
    # when more than one source row resolves to the same historical review.
    selected = {i.version_id: i for i in items if i.state == "completed" and "opening" in i.options}
    if not selected:
        return {}
    reviewed = completed_rows(job).filter(item_id__in=[i.pk for i in selected.values()])
    decisions = TransactionDecision.objects.filter(pk__in=reviewed.values("decision_id")).annotate(
        source_version=F("anchor__version_id")
    ).order_by("source_version")
    balances = {}
    for version, group in groupby(decisions.iterator(), key=lambda d: d.source_version):
        item = selected[version]
        balances[item.pk] = reconciliation(item.options, group, progress[item.pk]["total"])
    for item in selected.values():
        if item.pk not in balances:
            balances[item.pk] = reconciliation(item.options, (), progress[item.pk]["total"])
    return balances


def missing_periods_for(job, items):
    # Never infer missing statements from days without posted transactions.
    keys = {i.pk: (i.options["account_ref"], i.options["currency"]) for i in items
            if i.state == "completed" and "period_start" in i.options}
    if not keys:
        return {}
    visible = scope.all_visible_versions(job.proceeding)
    # Resolve corrections before filtering the account. Otherwise a statement
    # reassigned to a different account still fills a gap on the old one.
    latest = DocumentJobItem.objects.filter(
        job__proceeding=job.proceeding, job__actor=job.actor, state="completed", version__in=visible,
        options__has_key="period_start",
    ).order_by("version_id", "-pk").distinct("version_id").values("pk")
    series = DocumentJobItem.objects.filter(
        pk__in=latest, options__account_ref__in={account for account, _ in keys.values()},
        options__currency__in={currency for _, currency in keys.values()},
    ).values_list("options__account_ref", "options__currency", "options__period_start", "options__period_end")
    periods = defaultdict(list)
    for account, currency, start, end in series:
        periods[account, currency].append((start, end))
    gaps = {key: list(period_gaps(periods[key])) for key in set(keys.values())}
    return {pk: gaps[key] for pk, key in keys.items()}
