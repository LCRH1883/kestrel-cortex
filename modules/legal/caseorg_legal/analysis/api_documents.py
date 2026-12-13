"""Proceeding-scoped statement review. Never accept client-provided quotes, offsets or job owners."""

from decimal import Decimal

from django.core import signing
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from caseorg_core.cases import name_rejections
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import AnchorError, Segment, create_text_anchor, current_run, current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync.identity import uuid_for

from .document_models import DocumentJob, DocumentJobItem, DocumentRow, TransactionDecision
from .services import document_jobs as jobs
from .services.decision_input import Review, recorded_reviewer
from .services.document_layouts import Layout, template
from .services.mention_scan import names_digest, progress as mention_progress
from .services.document_reviews import balances_for, completed_rows, missing_periods_for, review_progress, reviewed_rows
from .services.transactions import RULE, parse_money, requires_check, suggest, warnings

HISTORY_SIZE = 20
HISTORY_SALT = "analysis.document-job-history"


class Source(serializers.Serializer):
    label = serializers.CharField(max_length=80)
    version = serializers.IntegerField(min_value=1, max_value=2**31-1)
    options = Layout(required=False)


class Selection(serializers.Serializer):
    request_id = serializers.UUIDField()
    operation = serializers.ChoiceField(list(jobs.OPERATIONS), default="statements")
    sources = Source(many=True, allow_empty=False, max_length=100)


class ReviewLogUnavailable(APIException):
    status_code = 503
    default_detail = "Could not record this review in the activity log. No changes were saved. Try again."
    default_code = "review_log_unavailable"


def _job(request, code, pk):
    job = get_object_or_404(DocumentJob.objects.select_related("actor", "proceeding"),
                            actor=request.user, proceeding__code=code, pk=pk)
    items = list(job.items.select_related("version__evidence_item", "version__blob", "run").order_by("pk"))
    # The UI scope embeds review.policy for the complete set, including sealed copies.
    ids = {item.version_id for item in items}
    if not items or not request.user.is_active or scope.all_visible_versions(job.proceeding).filter(pk__in=ids).count() != len(ids):
        raise Http404
    return job, items


def _status(job, items):
    states = {item.state for item in items}
    if states.intersection(jobs.ACTIVE):
        state = "running" if "running" in states else "queued" if "queued" in states else "waiting"
    else:
        state = next(iter(states)) if len(states) == 1 else "partial"
    flags = scope.flags_for_items(job.proceeding, [item.version.evidence_item for item in items])
    current = current_run_ids([item.version_id for item in items if item.run_id])
    statements = [item for item in items if item.operation == "statements"]
    progress = review_progress(job, statements)
    balances = balances_for(job, statements, progress)
    gaps = missing_periods_for(job, statements)
    progress.update(mention_progress(items))
    # Approved names are frozen when a scan starts. Say when they have changed since, never which names.
    names = (names_digest(name_rejections.dictionary(job.proceeding).terms)
             if any(item.operation == "mentions" for item in items) else None)
    sources = []
    for item in items:
        version = item.version
        extra = {"names_changed": item.options.get("names") != names} if item.operation == "mentions" else {}
        sources.append({"id": item.pk, "operation": item.operation, **extra,
                        "options": item.options if item.operation == "statements" else {},
                        "balance": balances.get(item.pk),
                        "review": progress.get(item.pk),
                        "missing_periods": gaps.get(item.pk, []), "label": version.evidence_item.label, "version": version.number,
                        "kind": version.kind, "state": item.state, "reason": item.reason,
                        "reason_code": jobs.reason_code(item), "can_retry": jobs.can_retry(item),
                        "flags": flags.get(version.evidence_item_id, []),
                        "processed": item.cursor, "generation": item.run.generation if item.run else None,
                        "stale": bool(item.run_id and (current.get(version.pk) != item.run_id or
                            item.source_hash != version.blob.sha256 or item.rule != jobs.rule_for(item)))})
    pending = any(p["reviewed"] < p["total"] for p in progress.values())
    return {"id": job.pk, "state": state, "created": job.created_at, "sources": sources, "needs_review": pending}


def _operation(request):
    return serializers.ChoiceField(list(jobs.OPERATIONS)).run_validation(
        request.query_params.get("operation", "statements"))


def _history(actor, proceeding, operation):
    # Exclude runs containing inaccessible versions before limiting the history.
    inaccessible = DocumentJobItem.objects.filter(job_id=OuterRef("pk")).exclude(
        version__in=scope.all_visible_versions(proceeding))
    matching = DocumentJobItem.objects.filter(job_id=OuterRef("pk"), operation=operation)
    return (DocumentJob.objects.filter(actor=actor, proceeding=proceeding)
            .filter(~Exists(inaccessible), Exists(matching)).annotate(count=Count("items"))
            .order_by("-created_at", "-pk"))


def _history_rows(runs):
    return [{"id": job.pk, "created": job.created_at, "count": job.count} for job in runs]


@api_view(["GET", "POST"])
def documents(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        form = Selection(data=request.data)
        form.is_valid(raise_exception=True)
        job = jobs.start(request.user, proceeding, **form.validated_data)
        return Response({"id": job.pk}, status=202)
    history = _history(request.user, proceeding, _operation(request))[:HISTORY_SIZE]
    return Response(_history_rows(history))


@api_view(["GET"])
def document_history(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    operation = _operation(request)
    history = _history(request.user, proceeding, operation)
    context = [request.user.pk, proceeding.pk, operation]
    before = request.query_params.get("before")
    if before is not None:
        token = serializers.CharField(max_length=512).run_validation(before)
        try:
            owner, created, pk = signing.loads(token, salt=HISTORY_SALT)
        except signing.BadSignature as exc:
            raise serializers.ValidationError({"before": "Invalid history cursor."}) from exc
        if owner != context:
            raise serializers.ValidationError({"before": "Invalid history cursor."})
        history = history.filter(Q(created_at__lt=created) | Q(created_at=created, pk__lt=pk))
    runs = list(history[:HISTORY_SIZE + 1])
    next_cursor = None
    if len(runs) > HISTORY_SIZE:
        runs.pop()
        last = runs[-1]
        next_cursor = signing.dumps([context, last.created_at.isoformat(), str(last.pk)], salt=HISTORY_SALT)
    return Response({"runs": _history_rows(runs), "next": next_cursor},
                    headers={"Cache-Control": "private, no-store"})


@api_view(["GET", "POST"])
def document_job(request, code, pk, action=None):
    job, items = _job(request, code, pk)
    if request.method == "POST":
        if action not in ("retry", "cancel"):
            raise Http404
        jobs.change(job, action)
        job, items = _job(request, code, pk)
    return Response(_status(job, items))


@api_view(["GET"])
def layout(request, code, pk, item_id):
    job, items = _job(request, code, pk)
    source = next((i for i in items if i.pk == item_id), None)
    if not source or source.state != "completed" or source.operation != "statements":
        raise Http404
    templates = {}
    recent = DocumentJobItem.objects.filter(
        job__actor=request.user, job__proceeding=job.proceeding, version__kind=source.version.kind,
        operation="statements",
        version__in=scope.all_visible_versions(job.proceeding), state="completed", options__has_key="name",
    ).order_by("-pk").values_list("options", flat=True)
    for options in recent.iterator(chunk_size=30):
        templates.setdefault(options["name"], template(options))
        if len(templates) == 30:
            break
    return Response({"sample": source.preview, "templates": list(templates.values())},
                    headers={"Cache-Control": "private, no-store"})


def _row(row, decision):
    block = row.block
    values = suggest(row)
    messages = [] if decision else warnings(row, values)
    if not decision and getattr(row, "seen_before", False):
        messages.append("An earlier review used this location. Check the changed source before accepting.")
    status = "needs_sources" if row.needs_sources else "proposed"
    original, changes = None, {}
    if decision:
        status = "accepted" if decision.accepted else "rejected"
        provenance = decision.provenance if isinstance(decision.provenance, dict) else {}
        saved = provenance.get("original")
        if isinstance(saved, dict):
            # Compare proposals before overlaying the reviewer's corrections. Remapping a column
            # must never turn an approved source row into a second transaction.
            original = {k: saved[k] for k in values if k in saved and type(saved[k]) in (str, int, type(None))}
            changes = {k: values[k] for k, before in original.items() if values[k] != before}
            if changes:
                messages.append("This reading or layout suggests different values. The earlier decision still applies.")
        if decision.accepted:
            values.update(date=decision.date, amount=str(decision.amount), currency=decision.currency,
                          direction=decision.direction, description=decision.description,
                          account=provenance.get("account", ""), posting_date=provenance.get("posting_date", ""),
                          balance=provenance.get("balance", ""), column=provenance.get("column"))
    return {"warnings": messages,
            "requires_check": not decision and requires_check(row, values),
            "original": original, "proposal_changes": changes,
            "reviewer": recorded_reviewer(decision.provenance) if decision else None,
            "reviewed_at": decision.created_at if decision else None,
            "id": row.pk, "block": row.block_id, "label": row.item.version.evidence_item.label, "version": row.item.version.number,
            "locator": row.locator, "sheet": block.heading_path[0] if block.heading_path else "",
            "page": block.page, "origin": block.origin, "headers": row.headers, "cells": row.cells,
            "status": status, "values": values, "anchor": decision.anchor_id if decision else None}


@api_view(["GET"])
def results(request, code, pk):
    job, items = _job(request, code, pk)
    query = completed_rows(job).select_related("block", "item__version__evidence_item")
    if request.query_params.get("source"):
        source = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(request.query_params["source"])
        query = query.filter(item_id=source)
    status = request.query_params.get("status")
    decisions = TransactionDecision.objects.filter(proceeding=job.proceeding)
    if status == "pending":
        query = query.filter(decision_id__isnull=True)
    elif status in ("proposed", "needs_sources"):
        query = query.filter(decision_id__isnull=True, needs_sources=status == "needs_sources")
    elif status in ("accepted", "rejected"):
        query = query.filter(decision_id__in=decisions.filter(accepted=status == "accepted").values("id"))
    cursor = serializers.IntegerField(min_value=0, max_value=2**63-1).run_validation(request.query_params.get("cursor", 0))
    rows = list(query.filter(pk__gt=cursor).order_by("pk")[:51])
    found = decisions.in_bulk([r.decision_id for r in rows if r.decision_id])
    return Response({"rows": [_row(r, found.get(r.decision_id)) for r in rows[:50]],
                     "next": rows[49].pk if len(rows) > 50 else None})


def conflict():
    return Response({"code": "reference_changed", "detail": "Source or review changed. Reopen the selection."},
                    status=409)


def _record_review(job, item, action, **detail):
    event = jobs.log(job, action, version=item.version_id, reading=item.run_id, generation=item.run.generation,
                     rule=item.rule, **detail)
    if event is None:
        # Raising inside the review transaction also rolls back any new source anchor.
        raise ReviewLogUnavailable()


@api_view(["POST"])
@transaction.atomic
def review_row(request, code, pk, row_id):
    job, _ = _job(request, code, pk)
    if row_id > 2**63 - 1:
        raise Http404
    eligible = reviewed_rows(DocumentRow.objects.filter(item__job=job, item__state="completed"), job.proceeding)
    row = get_object_or_404(eligible, pk=row_id)
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"detail": "A review action is required."})
    action = serializers.ChoiceField(["accept", "reject", "needs_sources"]).run_validation(request.data.get("action"))
    values = {}
    if action == "accept":
        form = Review(data=request.data.get("values"))
        form.is_valid(raise_exception=True)
        values = dict(form.validated_data)
    column = values.pop("column", None)
    item = row.item
    # Serialize decisions across two independently submitted jobs for the same version.
    version = DocumentVersion.objects.select_for_update(of=("self",)).select_related(
        "blob", "evidence_item"
    ).get(pk=item.version_id)
    if (not jobs.allowed(job, version) or current_run(version) != item.run or row.block.run_id != item.run_id
            or item.rule != jobs.rule_for(item) or version.blob.sha256 != item.source_hash
            or eligible.filter(pk=row.pk, decision_id__isnull=False).exists()
            or TransactionDecision.objects.filter(proceeding=job.proceeding, fingerprint=row.fingerprint).exists()):
        return conflict()
    if action == "needs_sources":
        if DocumentRow.objects.filter(pk=row.pk, needs_sources=False).update(needs_sources=True):
            _record_review(job, item, action, row=row.pk)
        row.needs_sources = True
        return Response(_row(row, None))
    if column is None:
        cell = next((c for c in row.cells if c["value"].strip() and "start" in c), None)
    else:
        cell = row.cells[column] if column < len(row.cells) else None
    if not cell or "start" not in cell or not cell["value"].strip():
        return Response({"detail": "Select a source cell with verifiable text."}, status=400)
    confirmed = values.pop("confirmed", False)
    if action == "accept":
        proposal = suggest(row)
        raw_amount = parse_money(cell["value"])
        if not raw_amount and "cached" not in cell:
            return Response({"detail": "Choose a numeric amount or a formula cell."}, status=400)
        uncertain = (not raw_amount or Decimal(raw_amount) != values["amount"] or requires_check(row, proposal)
                     or column != proposal["column"] or proposal["direction"] != values["direction"])
        if uncertain and not confirmed:
            return Response({"detail": "Confirm the corrected amount and direction against the source."}, status=400)
    extra = {k: str(values.pop(k, None) or "") for k in ("posting_date", "account")}
    balance = values.pop("balance", None)
    extra["balance"] = str(balance) if balance is not None else ""
    start, end = cell["start"], cell["end"]
    if row.block.text[start:end].split() != cell["value"].split():
        return conflict()
    segment = Segment(page=row.block.page, block=row.block.block_key or None, start=start, end=end)
    try:
        anchor = create_text_anchor(version=version, segments=[segment], user=request.user, run=item.run)
    except AnchorError as exc:
        raise serializers.ValidationError({"detail": str(exc)}) from exc
    decision = TransactionDecision.objects.create(
        actor=request.user, proceeding=job.proceeding, anchor=anchor, accepted=action == "accept",
        fingerprint=row.fingerprint, locator=row.locator,
        provenance={**extra, "confirmed": confirmed, "source_key": row.source_key, "options": item.options,
                    "rule": RULE, "reading": str(uuid_for(item.run)), "column": column,
                    "original": suggest(row), "source_hash": version.blob.sha256, "headers": row.headers,
                    "reviewer": request.user.get_username()[:150]},
        **values)
    _record_review(job, item, action, decision=decision.pk)
    return Response(_row(row, decision))
