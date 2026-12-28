"""Private, case-scoped history of accepted transactions, independent of local analysis jobs."""

import csv
import hashlib
import io
import json
from datetime import date
from itertools import batched

from django.core import signing
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.cases.merge_models import with_merged
from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.citations import services as citations
from caseorg_core.documents import scope
from caseorg_core.documents.csv_export import text_cell
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review import policy
from caseorg_core.sync.identity import uuids_for

from .document_models import TransactionDecision
from .mention_models import MentionDecision
from .services.decision_anchors import valid_position
from .services.decision_input import Review, amount_field, recorded_reviewer

PAGE = 50
MAX_EXPORT = 20_000
MAX_BYTES = 16 * 1024 * 1024
SALT = "analysis.private_statement_export.v2"
NO_STORE = {"Cache-Control": "private, no-store"}
BALANCE = Review().fields["balance"]


class Filters(serializers.Serializer):
    decision = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    version = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    before = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    from_date = serializers.DateField(required=False)
    to_date = serializers.DateField(required=False)
    account = serializers.CharField(max_length=120, required=False)
    person = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    amount = amount_field(required=False)

    def validate(self, data):
        if data.get("from_date", date.min) > data.get("to_date", date.max):
            raise serializers.ValidationError("The end date must be on or after the start date.")
        return data


def _filtered(query, proceeding, data):
    for field, lookup in (("decision", "pk"), ("version", "anchor__version_id"), ("from_date", "date__gte"),
                          ("to_date", "date__lte"), ("account", "provenance__account__iexact"),
                          ("amount", "amount")):
        if field in data:
            query = query.filter(**{lookup: data[field]})
    if "person" in data:
        # A reviewed name must occur inside the cited row, not merely on its page or elsewhere in the document.
        mentions = MentionDecision.objects.filter(
            proceeding=proceeding, party_id__in=with_merged([data["person"]]), outcome__in=MentionDecision.WITH_PERSON,
            anchor__run_id=OuterRef("anchor__run_id"), anchor__version_id=OuterRef("anchor__version_id"),
            anchor__segments__0__block_id=OuterRef("anchor__segments__0__block_id"),
            anchor__segments__0__start__gte=OuterRef("anchor__segments__0__start"),
            anchor__segments__0__end__lte=OuterRef("anchor__segments__0__end"),
        )
        query = query.filter(Exists(mentions))
    return query


def _accepted(proceeding):
    return TransactionDecision.objects.filter(
        proceeding=proceeding, accepted=True, anchor__version__in=scope.all_visible_versions(proceeding),
        anchor__run__version_id=F("anchor__version_id"), anchor__run__status=ExtractionRun.Status.READY,
    )


def _signature(query, expected_count):
    # These records are immutable. A different decision set, reading or grant invalidates the preview.
    result = hashlib.sha256()
    records = query.order_by("pk").values_list("pk", "fingerprint", "anchor_id", "anchor__run_id",
                                                "anchor__version_id", "anchor__quote_sha256")
    count = 0
    for count, row in enumerate(records[:expected_count + 1].iterator(), 1):
        result.update(json.dumps(row).encode())
    # Refuse to sign a different number of approvals than the totals shown to the reviewer.
    return result.hexdigest() if count == expected_count else None


def _sources(user, proceeding, query, destination):
    ids = set(query.values_list("anchor__version_id", flat=True).distinct())
    versions = DocumentVersion.objects.filter(pk__in=ids).select_related("blob", "evidence_item")
    permitted = {}
    for version in versions:
        access = policy.decide(user, proceeding, version=version, destination=destination)
        if not access.allowed:
            raise Http404
        permitted[version.pk] = (version, access.acquisition_id,
                                 [policy.FLAG_LABELS.get(flag, flag) for flag in access.flags])
    if set(permitted) != ids:
        raise Http404
    return permitted


def _balance(value):
    """Only a decimal rendered here can be written as an unescaped balance in a CSV."""
    if value == "":
        return ""
    if not isinstance(value, str):
        raise Changed
    try:
        return format(BALANCE.run_validation(value), ".4f")
    except serializers.ValidationError as exc:
        raise Changed from exc


def _records(query, sources, *, on_changed=None, include_source_key=False):
    """Validate pinned text in small batches. Never dereference a block outside an authorized reading."""
    query = query.select_related("anchor__version", "anchor__run").order_by("-pk")
    for group in batched(query.iterator(chunk_size=100), 100):
        run_ids = {d.anchor.run_id for d in group if d.anchor.version_id in sources}
        identities = uuids_for(ExtractionRun.objects.filter(pk__in=run_ids))
        block_ids = {seg.get("block_id") for d in group if isinstance(d.anchor.segments, list)
                     for seg in d.anchor.segments if isinstance(seg, dict) and type(seg.get("block_id")) is int
                     and 0 < seg["block_id"] < 2**63}
        blocks = SourceBlock.objects.filter(run_id__in=run_ids).only(
            "run_id", "heading_path", "block_key", "block_type", "text", "page", "geometry", "line_start", "line_end",
        ).in_bulk(block_ids)
        for decision in group:
            a = decision.anchor
            if a.version_id not in sources:
                raise Http404
            version, _, flags = sources[a.version_id]
            meta = decision.provenance
            if (not isinstance(meta, dict) or meta.get("source_hash") != version.blob.sha256
                    or any(not isinstance(meta.get(k, ""), str) for k in ("posting_date", "account"))
                    or decision.date is None or decision.amount is None or not decision.amount.is_finite()
                    or a.run_id not in identities or meta.get("reading") != str(identities[a.run_id])
                    or not valid_position(a, blocks=blocks)):
                if on_changed is not None:
                    on_changed(decision.pk)
                    continue
                raise Changed
            position = (f"PDF p. {a.page_start}" if a.page_start is not None
                        else citations.spreadsheet_label(a, blocks=blocks))
            if not position:
                if on_changed is not None:
                    on_changed(decision.pk)
                    continue
                raise Changed
            if a.page_start is None and any(
                attr.get("hidden") for segment in a.segments
                for attr in blocks[segment["block_id"]].geometry.get("attributes", {}).values()
            ):
                flags = [*flags, "Includes hidden workbook cells"]
            try:
                balance = _balance(meta.get("balance", ""))
            except Changed:
                if on_changed is None:
                    raise
                on_changed(decision.pk)
                continue
            yield {
                "id": decision.pk, "date": decision.date.isoformat(), "posting_date": meta.get("posting_date", ""),
                "description": decision.description, "account": meta.get("account", ""),
                "amount": str(decision.amount), "currency": decision.currency, "direction": decision.direction,
                "balance": balance, "source": version.evidence_item.label,
                "version": version.number,
                "generation": a.run.generation, "position": position, "quote": a.quote, "page": a.page_start,
                "anchor": a.pk, "reviewed_at": decision.created_at.isoformat(), "flags": flags,
                "reviewer": recorded_reviewer(meta),
                "source_hash": version.blob.sha256, "quote_hash": a.quote_sha256,
                **({"source_key": meta.get("source_key", ""), "locator": decision.locator} if include_source_key else {}),
            }


class Changed(Exception):
    """An exact source or the review set is no longer available."""


def _changed():
    return Response({"detail": "The transaction list or a cited source changed. Refresh and check the sources."},
                    status=409, headers=NO_STORE)


@api_view(["GET"])
def transactions(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    form = Filters(data=request.query_params)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    base = _accepted(proceeding)
    choices = DocumentVersion.objects.filter(pk__in=base.values("anchor__version_id")).select_related("evidence_item")
    people = Party.objects.filter(pk__in=MentionDecision.objects.filter(
        proceeding=proceeding, outcome__in=MentionDecision.WITH_PERSON,
        anchor__version__in=scope.all_visible_versions(proceeding),
    ).values("party_id")).order_by("name", "pk")
    query = _filtered(base, proceeding, data)
    summary = query.values("currency").order_by("currency").annotate(
        count=Count("pk"), credits=Sum("amount", filter=Q(direction="credit"), default=0),
        debits=Sum("amount", filter=Q(direction="debit"), default=0))
    totals = [{"currency": r["currency"], "count": r["count"], "credits": format(r["credits"], ".4f"),
               "debits": format(r["debits"], ".4f")} for r in summary]
    count = sum(t["count"] for t in totals)
    preview = None
    if 0 < count <= MAX_EXPORT:
        signature = _signature(query, count)
        if signature is None:
            return _changed()
        filter_args = {key: str(value) for key, value in data.items() if key != "before"}
        preview = signing.dumps([request.user.pk, proceeding.pk, filter_args, signature], salt=SALT, compress=True)
    page = query.filter(pk__lt=data["before"]) if "before" in data else query
    ids = list(page.order_by("-pk").values_list("pk", flat=True)[:PAGE + 1])
    selected = page.filter(pk__in=ids[:PAGE])
    sources = _sources(request.user, proceeding, selected, policy.UI)
    try:
        rows = list(_records(selected, sources))
    except Changed:
        return _changed()
    return Response({
        "rows": rows, "totals": totals, "count": count, "preview": preview, "limit": MAX_EXPORT,
        "sources": [{"id": v.pk, "label": v.evidence_item.label, "version": v.number}
                    for v in choices.order_by("evidence_item__label", "number")],
        "people": [{"id": p.pk, "name": p.display_name} for p in people[:200]],
        "next": ids[PAGE-1] if len(ids) > PAGE else None,
    }, headers=NO_STORE)


COLUMNS = ("date", "posting_date", "description", "account", "amount", "currency", "direction", "balance",
           "source", "version", "generation", "position", "quote", "source_hash", "quote_hash", "reviewed_at", "flags")


def _csv(query, sources):
    stream = io.BytesIO()
    stream.write(b"\xef\xbb\xbf")
    line = io.StringIO(newline="")
    writer = csv.writer(line, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS)
    stream.write(line.getvalue().encode())
    for record in _records(query, sources):
        line.seek(0)
        line.truncate(0)
        record["flags"] = " | ".join(record["flags"])
        # Only the validated decimal fields may be negative numbers. Treat all source text as untrusted.
        writer.writerow([record[k] if k in ("balance", "amount") else text_cell(str(record[k])) for k in COLUMNS])
        stream.write(line.getvalue().encode())
        if stream.tell() > MAX_BYTES:
            raise serializers.ValidationError({"detail": "CSV too large. Filter by source and try again."})
    return stream.getvalue()


@api_view(["POST"])
def export_transactions(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    if not isinstance(request.data, dict) or set(request.data) != {"preview"}:
        raise serializers.ValidationError({"detail": "Use the preview from the private transaction list."})
    token = serializers.CharField(max_length=4096).run_validation(request.data["preview"])
    try:
        actor, case, filter_args, expected = signing.loads(token, salt=SALT, max_age=900)
    except signing.BadSignature:
        return _changed()
    if actor != request.user.pk or case != proceeding.pk:
        raise Http404
    form = Filters(data=filter_args)
    form.is_valid(raise_exception=True)
    query = _filtered(_accepted(proceeding), proceeding, form.validated_data)
    count = query.count()
    if not 0 < count <= MAX_EXPORT or expected != _signature(query, count):
        return _changed()
    sources = _sources(request.user, proceeding, query, policy.EXPORT_PRIVATE)
    try:
        payload = _csv(query, sources)
    except Changed:
        return _changed()
    if expected != _signature(query, count) or _sources(request.user, proceeding, query, policy.EXPORT_PRIVATE) != sources:
        return _changed()
    event = audit.record(request.user, "analysis.transactions_exported", proceeding=proceeding,
                         detail={"count": count, "sources": len(sources), "destination": policy.EXPORT_PRIVATE})
    if event is None:
        return Response({"detail": "Could not log this export. No CSV was downloaded. Try again."},
                        status=503, headers=NO_STORE)
    response = HttpResponse(payload, content_type="text/csv; charset=utf-8", headers=NO_STORE)
    response["Content-Disposition"] = 'attachment; filename="private-transactions.csv"'
    return response



@api_view(["GET"])
def transaction_summary(request, code):
    from .services.transaction_summary import summarize

    proceeding = get_object_or_404(Proceeding, code=code)
    form = Filters(data=request.query_params)
    form.is_valid(raise_exception=True)
    try:
        return Response(summarize(request.user, proceeding, form.validated_data), headers=NO_STORE)
    except Changed:
        return _changed()
