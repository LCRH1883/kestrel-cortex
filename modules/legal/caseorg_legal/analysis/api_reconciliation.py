"""Case-scoped reviewer decisions; suggestions never book or undo an allocation."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.api import anchor_in_scope
from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from .api_transactions import Changed, _accepted, _records, _sources
from .reconciliation_models import PaymentAllocation, ReviewedInvoice
from .services.decision_input import Review, amount_field

WINDOW_DAYS = 90
MAX_ACTIVE = 200
MAX_CANDIDATES = 40
PREVIEW_AGE_SECONDS = 600
PREVIEW_SALT = "analysis.reconciliation.allocation-preview.v1"
ANCHOR_FIELDS = ("anchor__version__evidence_item", "anchor__run")


class Conflict(APIException):
    status_code = 409
    default_detail = "Reconciliation or one of its cited sources changed. Refresh and review the sources."


class AuditFailed(APIException):
    status_code = 503
    default_detail = "Could not log the decision. Nothing was changed."


def _id(**kwargs):
    return serializers.IntegerField(min_value=1, max_value=2**63 - 1, **kwargs)


class InvoiceInput(serializers.Serializer):
    anchor = _id()
    reference = serializers.CharField(max_length=80, min_length=3)
    date = serializers.DateField()
    amount = amount_field()
    currency = Review().fields["currency"]
    direction = Review().fields["direction"]
    confirmed = serializers.BooleanField()


class AllocationInput(serializers.Serializer):
    payment = _id()
    amount = amount_field()
    refund_of = _id(required=False)


class Confirmation(serializers.Serializer):
    confirmed = serializers.BooleanField()


class AllocationBatch(serializers.Serializer):
    entries = AllocationInput(many=True, min_length=1, max_length=20)

    def validate_entries(self, entries):
        if len({entry["payment"] for entry in entries}) != len(entries):
            raise serializers.ValidationError("Select each transaction once per confirmation.")
        return entries


class AllocationCommit(Confirmation):
    preview = serializers.CharField(max_length=8192)


def _confirmed(serializer, data):
    form = serializer(data=data)
    form.is_valid(raise_exception=True)
    result = dict(form.validated_data)
    if not result.pop("confirmed"):
        raise serializers.ValidationError({"detail": "Explicitly confirm the cited sources and amounts."})
    return result


def _log(user, proceeding, action, **detail):
    if audit.record(user, f"analysis.reconciliation_{action}", proceeding=proceeding, detail=detail) is None:
        raise AuditFailed()


def _source(user, proceeding, anchor):
    if (not scope.all_visible_versions(proceeding).filter(pk=anchor.version_id).exists()
            or not policy.decide(user, proceeding, version=anchor.version, destination=policy.UI).allowed):
        raise Http404
    if (not anchor.run_id or anchor.run.version_id != anchor.version_id
            or anchor.run.status != ExtractionRun.Status.READY or not anchor.quote
            or verify_anchor(anchor)["status"] != "resolved"):
        raise Conflict("The cited passage is no longer verifiable.")
    return {
        "source": anchor.version.evidence_item.label, "version": anchor.version.number,
        "page": anchor.page_start, "anchor": anchor.pk, "quote": anchor.quote[:500],
    }


def _invoices(proceeding):
    return ReviewedInvoice.objects.filter(proceeding=proceeding)


def _active(proceeding):
    return PaymentAllocation.objects.filter(invoice__proceeding=proceeding, undone_at__isnull=True)


def _payments(user, proceeding, ids):
    query = _accepted(proceeding).filter(pk__in=ids)
    try:
        rows = {row["id"]: row for row in _records(query, _sources(user, proceeding, query, policy.UI))}
    except Changed as exc:
        raise Conflict() from exc
    if rows.keys() != set(ids):
        raise Http404
    return rows


def _invoice_dict(invoice, source):
    return {"id": invoice.pk, "reference": invoice.reference, "date": invoice.date.isoformat(),
            "currency": invoice.currency, "amount": str(invoice.amount), "direction": invoice.direction, **source}


def _load_active(proceeding, **where):
    rows = list(_active(proceeding).filter(**where).order_by("pk")[:MAX_ACTIVE + 1])
    if len(rows) > MAX_ACTIVE:
        raise Conflict("This allocation set exceeds the review limit.")
    return rows


def _remaining(user, proceeding, payments, active, *, optional=False):
    invoice_ids = {row.invoice_id for row in active}
    invoices = _invoices(proceeding).filter(pk__in=invoice_ids).select_related(*ANCHOR_FIELDS)
    verified = set()
    for invoice in invoices:
        try:
            _source(user, proceeding, invoice.anchor)
        except (Http404, Conflict) as exc:
            if not optional:
                raise Conflict() from exc
        else:
            verified.add(invoice.pk)
    if not optional and verified != invoice_ids:
        raise Conflict()
    uncertain = {row.payment_id for row in active if row.invoice_id not in verified}
    remaining = {key: Decimal(row["amount"]) for key, row in payments.items() if key not in uncertain}
    for row in active:
        if row.payment_id in remaining:
            remaining[row.payment_id] -= row.amount
    return remaining


def _open_amount(invoice, active):
    return invoice.amount - sum(-row.amount if row.refund_of_id else row.amount for row in active)


def _invoice(proceeding, user, invoice_id):
    invoice = get_object_or_404(_invoices(proceeding).select_related(*ANCHOR_FIELDS), pk=invoice_id)
    return invoice, _source(user, proceeding, invoice.anchor)


@never_cache
@api_view(["GET", "POST"])
def invoices(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        query = _invoices(proceeding).filter(anchor__version__in=scope.all_visible_versions(proceeding))
        if "before" in request.query_params:
            query = query.filter(pk__lt=_id().run_validation(request.query_params["before"]))
        rows = list(query.select_related(*ANCHOR_FIELDS).order_by("-pk")[:31])
        return Response({"invoices": [_invoice_dict(row, _source(request.user, proceeding, row.anchor)) for row in rows[:30]],
                         "next": rows[29].pk if len(rows) == 31 else None})

    data = _confirmed(InvoiceInput, request.data)
    with transaction.atomic():
        Proceeding.objects.select_for_update().get(pk=proceeding.pk)
        anchor = anchor_in_scope(proceeding, data.pop("anchor"))
        source = _source(request.user, proceeding, anchor)
        if _invoices(proceeding).filter(anchor=anchor).exists():
            raise Conflict("This passage is already registered as an invoice.")
        invoice = ReviewedInvoice.objects.create(proceeding=proceeding, actor=request.user, anchor=anchor, **data)
        _log(request.user, proceeding, "invoice", invoice=invoice.pk, anchor=anchor.pk)
    return Response(_invoice_dict(invoice, source), status=201)


def _suggestions(user, proceeding, invoice, outstanding):
    end = date.fromordinal(min(invoice.date.toordinal() + WINDOW_DAYS, date.max.toordinal()))
    query = _accepted(proceeding).filter(
        currency=invoice.currency, direction=invoice.direction, date__range=(invoice.date, end),
    ).filter(Q(amount=outstanding) | Q(description__icontains=invoice.reference))
    hits = list(query.order_by("-date", "-pk").values_list("pk", flat=True)[:MAX_CANDIDATES + 1])
    ids = hits[:MAX_CANDIDATES]
    try:
        payments = _payments(user, proceeding, ids)
        used = _load_active(proceeding, payment_id__in=ids)
    except (Http404, Conflict):
        return [], True
    available = _remaining(user, proceeding, payments, used, optional=True)
    limited = len(hits) > MAX_CANDIDATES or len(available) != len(payments)
    pattern = re.compile(rf"(?<!\w){re.escape(invoice.reference)}(?!\w)", re.IGNORECASE)
    hits = []
    for row in payments.values():
        if row["id"] not in available:
            continue
        reference = bool(pattern.search(row["description"]))
        exact = available[row["id"]] == outstanding
        if available[row["id"]] <= 0 or not (reference or exact):
            continue
        same_amount = _accepted(proceeding).filter(currency=invoice.currency, direction=invoice.direction,
                                                  date=row["date"], amount=row["amount"]).exclude(pk=row["id"]).exists()
        hits.append({**row, "unallocated": str(available[row["id"]]), "reference_match": reference,
                     "exact_amount": exact, "possible_duplicate": same_amount})
    return sorted(hits, key=lambda row: (-row["reference_match"], -row["exact_amount"], row["date"], row["id"])), limited


@never_cache
@api_view(["GET", "POST"])
def invoice_detail(request, code, invoice_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        return _commit(request, proceeding, invoice_id)

    invoice, source = _invoice(proceeding, request.user, invoice_id)
    active = _load_active(proceeding, invoice=invoice)
    try:
        _payments(request.user, proceeding, {row.payment_id for row in active})
    except Http404 as exc:
        raise Conflict() from exc
    undone = list(invoice.allocations.filter(
        payment__in=_accepted(proceeding), undone_at__isnull=False,
    ).order_by("-pk")[:51])
    history = sorted([*active, *undone[:50]], key=lambda row: row.pk, reverse=True)
    payments = _payments(request.user, proceeding, {row.payment_id for row in history})
    selected_ids = request.query_params.getlist("payment")
    if len(selected_ids) > 20:
        raise serializers.ValidationError({"detail": "Select no more than 20 transactions."})
    selected_ids = {_id().run_validation(value) for value in selected_ids}
    selected = _payments(request.user, proceeding, selected_ids)
    available = _remaining(request.user, proceeding, selected, _load_active(proceeding, payment_id__in=selected_ids))
    outstanding = _open_amount(invoice, active)
    candidates, limited = _suggestions(request.user, proceeding, invoice, outstanding) if outstanding > 0 else ([], False)
    _source(request.user, proceeding, invoice.anchor)
    return Response({
        **_invoice_dict(invoice, source), "unallocated": format(outstanding, ".4f"),
        "history": [{"id": row.pk, "payment": payments[row.payment_id], "amount": str(row.amount),
                     "refund_of": row.refund_of_id, "undone_at": row.undone_at,
                     "created_at": row.created_at} for row in history],
        "history_limited": len(undone) > 50, "candidates": candidates,
        "selected": [{**row, "unallocated": str(available[row["id"]])} for row in selected.values()],
        "candidate_limit": MAX_CANDIDATES, "candidates_limited": limited, "window_days": WINDOW_DAYS,
    })


@dataclass
class AllocationPlan:
    rows: list[PaymentAllocation]
    review_rows: list[dict]
    before: Decimal
    after: Decimal
    state: str


def _plan(user, proceeding, invoice, entries):
    ids = {entry["payment"] for entry in entries}
    payments = _payments(user, proceeding, ids)
    invoice_rows = _load_active(proceeding, invoice=invoice)
    existing = _payments(user, proceeding, {row.payment_id for row in invoice_rows})
    if len(invoice_rows) + len(entries) > MAX_ACTIVE:
        raise Conflict("This invoice has reached the active allocation limit.")
    payment_rows = _load_active(proceeding, payment_id__in=ids)
    available = _remaining(user, proceeding, payments, payment_rows)
    before = outstanding = _open_amount(invoice, invoice_rows)
    same = {row.payment_id for row in invoice_rows}
    refundable = {row.pk: row.amount for row in invoice_rows if not row.refund_of_id}
    originals = {row.pk: row for row in invoice_rows if not row.refund_of_id}
    for row in invoice_rows:
        if row.refund_of_id:
            refundable[row.refund_of_id] -= row.amount
    rows, review_rows = [], []
    for entry in entries:
        pk, amount, original = entry["payment"], entry["amount"], entry.get("refund_of")
        payment = payments[pk]
        if (pk in same or payment["currency"] != invoice.currency or amount > available[pk]
                or payment["anchor"] == invoice.anchor_id):
            raise Conflict("This transaction is already applied, has incompatible currency or insufficient residual.")
        if original is not None:
            if (payment["direction"] == invoice.direction or refundable.get(original, Decimal(0)) < amount
                    or payment["date"] < existing[originals[original].payment_id]["date"]):
                raise Conflict("Select the original allocation and an opposite-direction transaction within its refundable amount.")
            refundable[original] -= amount
            outstanding += amount
        else:
            if payment["direction"] != invoice.direction or amount > outstanding:
                raise Conflict("The direction or amount does not fit the invoice residual. Record a refund separately.")
            outstanding -= amount
        rows.append(PaymentAllocation(invoice=invoice, payment_id=pk, amount=amount, refund_of_id=original, actor=user))
        review_rows.append({
            "payment": payment, "amount": str(amount), "before": str(available[pk]),
            "after": str(available[pk] - amount), "refund_of": original,
            "original_payment": existing[originals[original].payment_id] if original is not None else None,
        })

    # Include active row identities, not just sums: undo and reallocate can produce the same amounts
    # with a different underlying decision. Do not include descriptions or quotations in the token.
    active = {row.pk: row for row in [*invoice_rows, *payment_rows]}
    state = {
        "invoice": [invoice.anchor_id, invoice.anchor.quote_sha256, invoice.currency, str(invoice.amount),
                    invoice.reference, invoice.date.isoformat(), invoice.direction],
        "active": [[row.pk, row.invoice_id, row.payment_id, str(row.amount), row.refund_of_id]
                   for row in sorted(active.values(), key=lambda row: row.pk)],
        "payments": [[row["id"], row["anchor"], row["quote_hash"], row["source_hash"], row["date"],
                      row["currency"], row["direction"], row["amount"]]
                     for row in sorted((existing | payments).values(), key=lambda row: row["id"])],
    }
    signature = hashlib.sha256(json.dumps(state).encode()).hexdigest()
    _source(user, proceeding, invoice.anchor)
    _payments(user, proceeding, ids | {row.payment_id for row in invoice_rows})
    return AllocationPlan(rows, review_rows, before, outstanding, signature)


@never_cache
@api_view(["POST"])
def preview_allocations(request, code, invoice_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    form = AllocationBatch(data=request.data)
    form.is_valid(raise_exception=True)
    entries = form.validated_data["entries"]
    with transaction.atomic():
        Proceeding.objects.select_for_update().get(pk=proceeding.pk)
        invoice, source = _invoice(proceeding, request.user, invoice_id)
        plan = _plan(request.user, proceeding, invoice, entries)
        canonical = [{**entry, "amount": str(entry["amount"])} for entry in entries]
        preview = signing.dumps([request.user.pk, proceeding.pk, invoice.pk, canonical, plan.state],
                                salt=PREVIEW_SALT, compress=True)
    return Response({
        "preview": preview, "invoice": _invoice_dict(invoice, source), "entries": plan.review_rows,
        "before": format(plan.before, ".4f"), "after": format(plan.after, ".4f"),
    })


def _commit(request, proceeding, invoice_id):
    data = _confirmed(AllocationCommit, request.data)
    try:
        actor, case, target, entries, expected = signing.loads(
            data["preview"], salt=PREVIEW_SALT, max_age=PREVIEW_AGE_SECONDS,
        )
    except signing.BadSignature as exc:
        raise Conflict("The allocation preview is invalid or expired. Preview the amounts again.") from exc
    if (actor, case, target) != (request.user.pk, proceeding.pk, invoice_id):
        raise Http404
    form = AllocationBatch(data={"entries": entries})
    form.is_valid(raise_exception=True)
    with transaction.atomic():
        Proceeding.objects.select_for_update().get(pk=proceeding.pk)
        invoice, _ = _invoice(proceeding, request.user, invoice_id)
        plan = _plan(request.user, proceeding, invoice, form.validated_data["entries"])
        if expected != plan.state:
            raise Conflict("The invoice or transaction balance changed. Preview the amounts again.")
        created = PaymentAllocation.objects.bulk_create(plan.rows)
        ids = [row.pk for row in created]
        _log(request.user, proceeding, "allocated", invoice=invoice.pk, allocations=ids)
    return Response({"allocations": ids}, status=201)


@never_cache
@api_view(["POST"])
def undo(request, code, invoice_id, allocation_id):
    proceeding = get_object_or_404(Proceeding, code=code)
    _confirmed(Confirmation, request.data)
    with transaction.atomic():
        Proceeding.objects.select_for_update().get(pk=proceeding.pk)
        invoice, _ = _invoice(proceeding, request.user, invoice_id)
        active = _load_active(proceeding, invoice=invoice)
        _payments(request.user, proceeding, {entry.payment_id for entry in active})
        row = next((entry for entry in active if entry.pk == allocation_id), None)
        if row is None:
            raise Http404
        if any(entry.refund_of_id == row.pk for entry in active):
            raise Conflict("Undo the active refunds before undoing their original allocation.")
        if row.refund_of_id and row.amount > _open_amount(invoice, active):
            raise Conflict("Undo the allocations covering the refunded amount first.")
        row.undone_at, row.undone_by = timezone.now(), request.user
        row.save(update_fields=["undone_at", "undone_by"])
        _log(request.user, proceeding, "undone", invoice=invoice.pk, allocation=row.pk)
    return Response(status=204)
