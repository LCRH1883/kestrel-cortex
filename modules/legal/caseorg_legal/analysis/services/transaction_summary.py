"""Coverage and exact decimal totals for permitted statements and reviewed allocations."""

from collections import Counter, defaultdict
from decimal import Decimal
from re import fullmatch

from django.db.models import F
from django.http import Http404

from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from ..api_reconciliation import Conflict, _source
from ..api_transactions import Changed, _accepted, _filtered, _records, _signature, _sources
from ..document_models import DocumentJobItem, DocumentRow, TransactionDecision
from ..reconciliation_models import PaymentAllocation
from .document_jobs import rule_for
from .document_reviews import reviewed_rows
from .transaction_paths import recorded_paths

ZERO = Decimal(0)


def _source_key(row):
    key = row["source_key"]
    if isinstance(key, str) and fullmatch(r"[0-9a-f]{64}", key):
        return row["source_hash"], key
    return row["source_hash"], row["locator"], row["quote_hash"]


def _amount_summary():
    return {
        "count": 0, "credits": ZERO, "debits": ZERO,
        "allocated_debits": ZERO, "allocated_credits": ZERO, "refund_debits": ZERO, "refund_credits": ZERO,
    }


def _coverage(user, proceeding, filters, visible):
    jobs = DocumentJobItem.objects.filter(
        job__actor=user, job__proceeding=proceeding, operation="statements", version__in=visible,
    )
    pinned = TransactionDecision.objects.filter(proceeding=proceeding, anchor__version__in=visible)
    selected = filters.get("version")
    if selected is not None:
        visible = visible.filter(pk=selected)
    elif "decision" in filters:
        visible = visible.filter(pk__in=pinned.filter(pk=filters["decision"]).values("anchor__version_id"))
    else:
        visible = visible.filter(
            pk__in=jobs.values("version_id").union(pinned.values("anchor__version_id")),
        )
    jobs = jobs.filter(version__in=visible).select_related("version__evidence_item", "version__blob", "run")
    chosen = {
        item.version_id: item for item in jobs.order_by("version_id", "-pk").distinct("version_id")
    }
    version_ids = list(visible.order_by("pk").values_list("pk", flat=True))
    current = current_run_ids(version_ids)
    counts = Counter()
    complete = {}
    for version_id in version_ids:
        item = chosen.get(version_id)
        if item is None:
            counts["unscanned_source"] += 1
        elif item.state != "completed":
            counts["unreadable_source" if item.state == "failed" else "unfinished_source"] += 1
        elif (not item.run_id or current.get(version_id) != item.run_id
              or item.source_hash != item.version.blob.sha256 or item.rule != rule_for(item)):
            counts["stale_source"] += 1
        else:
            complete[item.pk] = item
            if not item.mapping and not item.options.get("mapping") and not item.preview:
                counts["unmapped_source"] += 1
            elif any(sample.get("kind") == "unmapped" for sample in item.preview):
                counts["unmapped_source"] += 1
    rows = reviewed_rows(DocumentRow.objects.filter(
        item_id__in=complete, block__run_id=F("item__run_id"),
    ), proceeding)
    coverage_rows = list(rows.values_list("fingerprint", "needs_sources", "decision_id"))
    by_decision = dict(TransactionDecision.objects.filter(
        proceeding=proceeding, pk__in={entry[2] for entry in coverage_rows if entry[2]},
        anchor__version__in=visible, anchor__run__status=ExtractionRun.Status.READY,
    ).values_list("pk", "accepted"))
    seen = set()
    for fingerprint, needs_sources, decision_id in coverage_rows:
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        if decision_id in by_decision:
            counts["reviewed_rows"] += 1
            if not by_decision[decision_id]:
                counts["rejected_row"] += 1
        elif needs_sources:
            counts["needs_sources_row"] += 1
        else:
            counts["unreviewed_row"] += 1
    return {
        "source_versions": len(version_ids), "completed_sources": len(complete),
        "identified_rows": len(seen), "reviewed_rows": counts.pop("reviewed_rows", 0),
    }, set(version_ids), counts


def _aggregate_allocations(user, proceeding, visible, rows_by_id, canonical, totals, exceptions):
    # Eligibility precedes the aggregate, including the invoice and the original payment of a refund.
    active = PaymentAllocation.objects.filter(
        invoice__proceeding=proceeding, invoice__anchor__version__in=visible, undone_at__isnull=True,
    )
    eligible_originals = active.filter(
        refund_of__isnull=True, payment__in=_accepted(proceeding),
        payment__currency=F("invoice__currency"), payment__direction=F("invoice__direction"),
    ).values("pk")
    rows = active.filter(payment_id__in=rows_by_id).select_related(
        "invoice__anchor__version__evidence_item", "invoice__anchor__run",
        "refund_of__payment__anchor__version__evidence_item", "refund_of__payment__anchor__run",
    )
    allow_refunds = set(eligible_originals.filter(pk__in=rows.values("refund_of_id")).values_list("pk", flat=True))
    verified_invoices = {}
    originals = {}
    totals_by_transaction = defaultdict(lambda: ZERO)
    allocation_versions = set()
    chosen = {}
    invalid = set()
    for row in rows.order_by("pk").iterator(chunk_size=100):
        payment = rows_by_id[row.payment_id]
        if row.invoice_id not in verified_invoices:
            try:
                _source(user, proceeding, row.invoice.anchor)
            except Http404:
                raise Changed from None
            except Conflict:
                verified_invoices[row.invoice_id] = False
            else:
                verified_invoices[row.invoice_id] = True
        if not verified_invoices[row.invoice_id] or payment["currency"] != row.invoice.currency:
            exceptions["unverified_allocation"] += 1
            continue
        allocation_versions.add(row.invoice.anchor.version_id)
        is_refund = row.refund_of_id is not None
        original_source = None
        if is_refund:
            if row.refund_of_id not in allow_refunds:
                continue
            original = row.refund_of
            if original.pk not in originals:
                query = _accepted(proceeding).filter(pk=original.payment_id)
                sources = _sources(user, proceeding, query, policy.UI)
                originals[original.pk] = next(_records(
                    query, sources, on_changed=lambda _: None, include_source_key=True,
                ), None)
            original_record = originals[original.pk]
            if (original.invoice_id != row.invoice_id or original_record is None
                    or payment["direction"] == row.invoice.direction or row.amount > original.amount):
                exceptions["unverified_allocation"] += 1
                continue
            allocation_versions.add(original.payment.anchor.version_id)
            original_source = _source_key(original_record)
        elif payment["direction"] != row.invoice.direction:
            exceptions["unverified_allocation"] += 1
            continue
        transaction = canonical[row.payment_id]
        allocation_key = (transaction, row.invoice_id, original_source)
        existing = chosen.get(allocation_key)
        if existing:
            if existing[1] != row.amount:
                invalid.add(transaction)
            else:
                exceptions["duplicate_allocation"] += 1
            continue
        totals_by_transaction[transaction] += row.amount
        chosen[allocation_key] = (payment, row.amount, is_refund)

    invalid.update(key for key, total in totals_by_transaction.items() if total > Decimal(rows_by_id[key]["amount"]))
    exceptions["overallocated_transaction"] += len(invalid)
    for (key, _, _), (row, amount, is_refund) in chosen.items():
        if key in invalid:
            continue
        field = ("refund_" if is_refund else "allocated_") + row["direction"] + "s"
        totals[row["currency"]][field] += amount
    return allocation_versions


def summarize(user, proceeding, filters):
    """Verified totals for all approved rows matching the selectors, before any page limit."""
    visible = policy.readable_versions(user, proceeding, scope.all_visible_versions(proceeding), policy.UI)
    coverage, coverage_ids, exceptions = _coverage(user, proceeding, filters, visible)
    query = _filtered(_accepted(proceeding), proceeding, filters)
    count = query.count()
    signature = _signature(query, count)
    if signature is None:
        raise Changed
    unreadable = set()
    sources = _sources(user, proceeding, query, policy.UI)
    groups = defaultdict(list)
    for row in _records(query, sources, on_changed=unreadable.add, include_source_key=True):
        if (row["direction"] not in {"credit", "debit"} or not fullmatch(r"[A-Z]{3}", row["currency"])
                or Decimal(row["amount"]) <= ZERO):
            unreadable.add(row["id"])
            continue
        groups[_source_key(row)].append({key: row[key] for key in (
            "id", "date", "direction", "account", "amount", "currency",
            "source", "version", "page", "anchor", "position",
        )})
    rows_by_id, canonical, totals = {}, {}, defaultdict(_amount_summary)
    exceptions["unreadable_review"] = len(unreadable)
    for group in groups.values():
        if len({(row["date"], row["direction"], row["account"], row["amount"], row["currency"]) for row in group}) != 1:
            exceptions["conflicting_reviews"] += len(group)
            continue
        newest = group[0]
        exceptions["duplicate_review"] += len(group) - 1
        total = totals[newest["currency"]]
        total["count"] += 1
        total[newest["direction"] + "s"] += Decimal(newest["amount"])
        for row in group:
            rows_by_id[row["id"]] = row
            canonical[row["id"]] = newest["id"]
    allocation_versions = _aggregate_allocations(user, proceeding, visible, rows_by_id, canonical, totals, exceptions)
    paths, paths_limited = recorded_paths(user, proceeding, visible, query, rows_by_id.values())
    source_ids = coverage_ids | allocation_versions
    # Incomplete or revoked readers must not contribute stale counts to the response.
    if (source_ids - set(visible.filter(pk__in=source_ids).values_list("pk", flat=True))
            or _signature(query, count) != signature or _sources(user, proceeding, query, policy.UI) != sources):
        raise Changed
    excluded = {"rejected_row", "duplicate_review", "duplicate_allocation"}
    return {
        "source_paths": paths, "source_paths_limited": paths_limited,
        "totals": [{
            "currency": currency, "count": total["count"],
            **{key: format(value, ".4f") for key, value in total.items() if key != "count"},
            "cash_net": format(total["credits"] - total["debits"], ".4f"),
            "net_paid": format(total["allocated_debits"] - total["refund_credits"], ".4f"),
            "net_received": format(total["allocated_credits"] - total["refund_debits"], ".4f"),
        } for currency, total in sorted(totals.items())],
        "coverage": {
            **coverage, "reviewed_matches": count,
            "counted_transactions": sum(t["count"] for t in totals.values()),
            "complete": bool(coverage["source_versions"]) and not any(
                value for reason, value in exceptions.items() if reason not in excluded
            ),
            "exceptions": {reason: count for reason, count in sorted(exceptions.items()) if count},
        },
    }
