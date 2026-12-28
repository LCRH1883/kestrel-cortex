"""Evidence Inbox: the list, assigning to a case, status, bulk changes and importing files."""

from __future__ import annotations

import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Case, Count, Exists, F, IntegerField, OuterRef, Prefetch, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, Lower, NullIf
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant
from caseorg_core.correspondence.services import sorting, visibility
from caseorg_core.correspondence.services.inbox_folders import folder_items
from caseorg_core.documents import scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import CORRESPONDENCE, MAIL_AREAS, ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion, FamilyLink, UseGrant
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.sync.labels import NoLabelBlock
from caseorg_core.extraction.models import ExtractionRun

from . import policy, services
from .models import ImportBatch, InboxEntry, ReviewDecision
from .api_common import _flag
from .api_processing import _latest_runs, _run_brief

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


# ---------------------------------------------------------------- inbox


def _inbox_rows(acquisitions, *, permitted=None) -> list[dict]:
    acquisitions = list(acquisitions)
    pairs = {(a.evidence_item_id, a.blob_id) for a in acquisitions}
    runs = _latest_runs(pairs)
    versions = {
        (v.evidence_item_id, v.blob_id): v
        for v in DocumentVersion.objects.filter(evidence_item_id__in={i for i, _ in pairs})
    }
    blob_ids = {a.blob_id for a in acquisitions}
    same_blob: dict[int, list[tuple[int, str]]] = {}
    others = permitted if permitted is not None else Acquisition.objects.all()
    for other in others.filter(blob_id__in=blob_ids).select_related("evidence_item"):
        same_blob.setdefault(other.blob_id, []).append((other.id, other.evidence_item.label))
    flags_by_item = policy.private_review_flags([a.evidence_item for a in acquisitions])

    rows = []
    for a in acquisitions:
        item = a.evidence_item
        try:
            entry = a.inbox_entry
        except InboxEntry.DoesNotExist:
            entry = services.entry_for(a)
        grants = [g for g in a.grants.all()]
        version = versions.get((a.evidence_item_id, a.blob_id))
        flags = flags_by_item.get(item.pk, [])
        codes = {f["code"] for f in flags}
        rows.append(
            {
                "id": a.id,
                "label": item.label,
                "area": item.area,
                "title": item.title,
                "is_synthetic": item.is_synthetic,
                "original_filename": a.original_filename,
                "method": a.method,
                "method_label": a.get_method_display(),
                "received_from": a.received_from,
                "received_on": a.received_on,
                "origin_proceeding": a.origin_proceeding.code if a.origin_proceeding else None,
                "conditions": a.conditions,
                "created_at": a.created_at,
                "sent_at": getattr(a, "_sent_at", None),
                "sender_name": getattr(a, "_sender_name", None),
                "sender_address": getattr(a, "_sender_address", None),
                "direction": getattr(a, "_direction", None) or "",
                "has_attachments": getattr(a, "_has_attachments", False),
                "kind": version.kind if version else None,
                "version": version.number if version else None,
                "size": a.blob.size if a.blob_id else 0,  # 0: a physical item with no file
                "status": entry.intake_status,
                "status_label": entry.get_intake_status_display(),
                "notes": entry.notes,
                "batch": (
                    {"id": entry.batch_id, "label": str(entry.batch), "created_at": entry.batch.created_at}
                    if entry.batch_id else None
                ),
                "proceedings": [
                    {
                        "code": g.proceeding.code,
                        "purpose": g.purpose,
                        "audience": g.audience,
                        "status": g.status,
                    }
                    for g in grants
                ],
                "duplicates": [
                    {"acquisition_id": oid, "label": label}
                    for oid, label in same_blob.get(a.blob_id, [])
                    if oid != a.id
                ],
                "processing": _run_brief(runs.get((a.evidence_item_id, a.blob_id))),
                "flags": flags,
                "needs_privilege_review": bool(
                    codes & {policy.PRIVILEGE_POTENTIAL, policy.PRIVILEGE_DISPUTED}
                ),
            }
        )
    return rows


def _inbox_queryset():
    return Acquisition.objects.select_related(
        "evidence_item", "blob", "origin_proceeding", "inbox_entry", "inbox_entry__batch"
    ).prefetch_related(Prefetch("grants", queryset=UseGrant.objects.select_related("proceeding")))


@api_view(["GET"])
def inbox(request: Request) -> Response:
    """?status=a,b &source=<method> &received_from= &batch= &proceeding= &q= &kind= &age=1d|7d|30d|older30
    &has_failed_jobs=1 &needs_privilege_review=1 &no_case=1 &duplicates=1 &count_only=1 (just {total})
    &files=1: everything but emails and letters (those are listed with &correspondence=1), for Inbox -> Files.
    Correspondence (&correspondence=1): emails and letters only (attachments are inside their email), &sorted=1 for
    those in a case, &direction=sent|received, and sort_counts {unsorted, sorted, all}."""
    # Work still to do first: not reviewed, in review, set aside; then sorted / out of scope.
    order = Case(
        When(inbox_entry__isnull=True, then=Value(0)),
        When(inbox_entry__intake_status=InboxEntry.Status.UNREVIEWED, then=Value(0)),
        When(inbox_entry__intake_status=InboxEntry.Status.IN_REVIEW, then=Value(1)),
        When(inbox_entry__intake_status=InboxEntry.Status.DEFERRED, then=Value(2)),
        default=Value(3),
        output_field=IntegerField(),
    )
    qs = _inbox_queryset().annotate(_order=order).order_by("_order", "-created_at")
    p = request.query_params
    correspondence = _flag(request, "correspondence")
    files_only = not correspondence and _flag(request, "files")
    outlook_items = None
    proc = p.get("proceeding", "").strip()
    proceeding = None
    permitted = None
    if proc:
        proceeding = get_object_or_404(Proceeding, code=proc)
        permitted = scope.visible_acquisitions(proceeding)
        qs = qs.filter(pk__in=permitted)
    if correspondence:
        attachments = visibility.child_links(proceeding) if proceeding else FamilyLink.objects.all()
        sender = CorrespondenceParticipant.objects.filter(
            correspondence__evidence_item_id=OuterRef("evidence_item_id"),
            role__in=[CorrespondenceParticipant.Role.FROM, CorrespondenceParticipant.Role.SENDER],
        ).order_by("role", "position", "pk")
        qs = qs.filter(evidence_item__area="correspondence").annotate(
            _sent_at=F("evidence_item__correspondence__sent_at"),
            _direction=F("evidence_item__correspondence__direction"),
            _sender_name=Subquery(sender.values("display_name")[:1]),
            _sender_address=Subquery(sender.values("address")[:1]),
            _has_attachments=Exists(attachments.filter(
                parent_version__evidence_item_id=OuterRef("evidence_item_id"),
                parent_version__blob_id=OuterRef("blob_id"), child_version__isnull=False,
                child_item__trashed_at__isnull=True,
                role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE],
            )),
        )
        sort = p.get("sort", "-sent")
        columns = {
            "sent": F("_sent_at"),
            "subject": Lower("evidence_item__title"),
            "label": F("evidence_item__label"),
            "added": F("created_at"),
            "from": Lower(Coalesce(NullIf("_sender_name", Value("")), NullIf("_sender_address", Value("")))),
        }
        column = columns.get(sort.removeprefix("-"))
        if column is None:
            raise serializers.ValidationError({"sort": "Choose from, sent, subject, label or added."})
        direction = column.desc if sort.startswith("-") else column.asc
        qs = qs.order_by(direction(nulls_last=True), "-pk")
        if p.get("mail_account") or p.get("mail_folder"):
            account_id = serializers.IntegerField(min_value=1).run_validation(p.get("mail_account"))
            folder = serializers.CharField(max_length=200).run_validation(p.get("mail_folder"))
            outlook_items = folder_items(request.user, account_id, folder)
            qs = qs.filter(evidence_item__in=outlook_items)
        if p.get("direction") == "sent":
            qs = qs.filter(_direction=Correspondence.Direction.OUTGOING)
        elif p.get("direction") == "received":
            qs = qs.exclude(_direction=Correspondence.Direction.OUTGOING)
        # An email's attachments are listed inside it and sorted with it, never on their own rows.
        qs = qs.exclude(sorting.is_part())
        in_a_case = Exists(UseGrant.objects.filter(acquisition_id=OuterRef("pk"), status=UseGrant.Status.APPROVED))
        sort_counts = qs.aggregate(
            all=Count("pk", distinct=True),
            sorted=Count("pk", distinct=True, filter=in_a_case),
        )
        sort_counts["unsorted"] = sort_counts["all"] - sort_counts["sorted"]
        if _flag(request, "sorted"):
            qs = qs.filter(in_a_case)
    elif files_only:
        qs = qs.exclude(evidence_item__area="correspondence")
    if status := p.get("status"):
        statuses = status.split(",")
        cond = Q(inbox_entry__intake_status__in=statuses)
        if InboxEntry.Status.UNREVIEWED in statuses:
            cond |= Q(inbox_entry__isnull=True)
        qs = qs.filter(cond)
    if source := p.get("source"):
        qs = qs.filter(method=source)
    if received_from := p.get("received_from"):
        qs = qs.filter(received_from__icontains=received_from)
    if batch := p.get("batch"):
        qs = qs.filter(inbox_entry__batch_id=batch)
    no_case = _flag(request, "no_case")
    if q := p.get("q", "").strip():
        qs = qs.filter(
            Q(evidence_item__label__icontains=q)
            | Q(evidence_item__title__icontains=q)
            | Q(original_filename__icontains=q)
            | Q(received_from__icontains=q)
        )
    if kind := p.get("kind"):
        qs = qs.filter(evidence_item__versions__kind=kind, evidence_item__versions__blob=F("blob")).distinct()
    if age := p.get("age"):
        now = timezone.now()
        days = {"1d": 1, "7d": 7, "30d": 30}.get(age)
        if days:
            qs = qs.filter(created_at__gte=now - timedelta(days=days))
        elif age == "older30":
            qs = qs.filter(created_at__lt=now - timedelta(days=30))
    if no_case:
        qs = qs.exclude(grants__status=UseGrant.Status.APPROVED)

    if _flag(request, "has_failed_jobs"):
        latest = ExtractionRun.objects.filter(
            version__evidence_item_id=OuterRef("evidence_item_id"), version__blob_id=OuterRef("blob_id"),
        ).order_by("version_id", "-generation")
        qs = qs.alias(_job_status=Subquery(latest.values("status")[:1])).filter(
            _job_status__in=[ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW, ExtractionRun.Status.UNSUPPORTED],
        )
    # &count_only=1: just {total}, for counts beside the Inbox queues (privilege and duplicate checks are not applied).
    if _flag(request, "count_only"):
        return Response({"total": qs.count()})

    # Resolve a deep link beyond the first thousand without bypassing the current queue or scope.
    if "item_id" in p:
        item_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(p["item_id"])
        qs = qs.filter(pk=item_id)
    rows = _inbox_rows(qs[:1000], permitted=permitted)
    if _flag(request, "needs_privilege_review"):
        rows = [r for r in rows if r["needs_privilege_review"]]
    if _flag(request, "duplicates"):
        rows = [r for r in rows if r["duplicates"]]

    scope_entries = InboxEntry.objects.all()
    if correspondence:
        scope_entries = scope_entries.filter(acquisition__evidence_item__area="correspondence")
        if outlook_items is not None:
            scope_entries = scope_entries.filter(acquisition__evidence_item__in=outlook_items)
    elif files_only:
        scope_entries = scope_entries.exclude(acquisition__evidence_item__area="correspondence")
    if permitted is not None:
        scope_entries = scope_entries.filter(acquisition_id__in=permitted)
    elif no_case:
        scope_entries = scope_entries.exclude(acquisition__grants__status=UseGrant.Status.APPROVED)

    batch_qs = ImportBatch.objects.all()
    if proc or no_case or correspondence:
        batch_ids = scope_entries.exclude(batch_id__isnull=True).values_list("batch_id", flat=True).distinct()
        batch_qs = batch_qs.filter(id__in=batch_ids)

    batches = [
        {"id": b.id, "label": str(b), "source_type": b.source_type, "status": b.status, "counts": b.counts,
         "created_at": b.created_at}
        for b in batch_qs[:200]
    ]
    counts = {
        s: scope_entries.filter(intake_status=s).count() for s in InboxEntry.Status.values
    }
    body = {"results": rows, "total": len(rows), "batches": batches, "status_counts": counts}
    if correspondence:
        body["sort_counts"] = sort_counts  # Unsorted (in no case yet), Sorted (in a case), All
    return Response(body)


class AssignForm(serializers.Serializer):
    proceeding = serializers.SlugField()
    purpose = serializers.ChoiceField(UseGrant.Purpose.choices, default=UseGrant.Purpose.LITIGATION)
    audience = serializers.ChoiceField(UseGrant.Audience.choices, default=UseGrant.Audience.PRIVATE)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    relevance = serializers.ChoiceField(
        ReviewDecision.Relevance.choices, default=ReviewDecision.Relevance.POTENTIALLY_RELEVANT
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="")


def _assignment(request: Request, acquisitions: list[Acquisition], proceeding: Proceeding, data: dict) -> dict:
    if _flag(request, "dry_run"):
        plan = services.plan_assign(acquisitions, proceeding, data["purpose"], data["audience"])
    else:
        plan = services.assign(
            acquisitions, proceeding, purpose=data["purpose"], audience=data["audience"], user=request.user,
            basis=data["basis"], relevance=data["relevance"], rationale=data["rationale"],
        )
    return {"proceeding": proceeding.code, "items": plan, "count": len(plan)}


def _do_assign(request: Request, acquisitions: list[Acquisition], data: dict) -> Response:
    if codes := data.get("proceedings"):
        cases = Proceeding.objects.in_bulk(codes, field_name="code")
        if len(cases) != len(codes):
            return Response({"detail": "One or more selected cases no longer exist."}, status=404)
        with transaction.atomic():
            results = [_assignment(request, acquisitions, cases[code], data) for code in codes]
        return Response({"dry_run": _flag(request, "dry_run"), "cases": results, "count": len(acquisitions)})
    proceeding = get_object_or_404(Proceeding, code=data["proceeding"])
    return Response({"dry_run": _flag(request, "dry_run"), **_assignment(request, acquisitions, proceeding, data)})


@api_view(["POST"])
def inbox_assign(request: Request, acquisition_id: int) -> Response:
    """Assign one copy to a proceeding: approved grant + review decision + "classified". ?dry_run=1 previews."""
    form = AssignForm(data=request.data)
    form.is_valid(raise_exception=True)
    acq = get_object_or_404(_inbox_queryset(), pk=acquisition_id)
    return _do_assign(request, [acq], form.validated_data)


class StatusForm(serializers.Serializer):
    status = serializers.ChoiceField(InboxEntry.Status.choices)
    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None)


@api_view(["POST"])
def inbox_status(request: Request, acquisition_id: int) -> Response:
    form = StatusForm(data=request.data)
    form.is_valid(raise_exception=True)
    acq = get_object_or_404(_inbox_queryset(), pk=acquisition_id)
    services.set_status(acq, form.validated_data["status"], request.user, form.validated_data["notes"])
    return Response(_inbox_rows([_inbox_queryset().get(pk=acq.pk)])[0])


class BulkForm(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=500)
    action = serializers.ChoiceField(["assign", "status"])
    proceeding = serializers.SlugField(required=False)
    proceedings = serializers.ListField(child=serializers.SlugField(), min_length=1, max_length=20, required=False)
    purpose = serializers.ChoiceField(UseGrant.Purpose.choices, default=UseGrant.Purpose.LITIGATION)
    audience = serializers.ChoiceField(UseGrant.Audience.choices, default=UseGrant.Audience.PRIVATE)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    relevance = serializers.ChoiceField(
        ReviewDecision.Relevance.choices, default=ReviewDecision.Relevance.POTENTIALLY_RELEVANT
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(InboxEntry.Status.choices, required=False)

    def validate(self, attrs):
        if attrs["action"] == "assign":
            if bool(attrs.get("proceeding")) == bool(attrs.get("proceedings")):
                raise serializers.ValidationError({"proceedings": "Choose one or more cases in a single selection."})
            if "proceedings" in attrs:
                attrs["proceedings"] = list(dict.fromkeys(attrs["proceedings"]))
        if attrs["action"] == "status" and not attrs.get("status"):
            raise serializers.ValidationError({"status": "Choose a status"})
        return attrs


@api_view(["POST"])
def inbox_bulk(request: Request) -> Response:
    """Bulk assign or status change for selected copies. ?dry_run=1 lists affected items."""
    form = BulkForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    acqs = list(_inbox_queryset().filter(pk__in=data["ids"]).order_by("created_at", "pk"))
    missing = set(data["ids"]) - {a.id for a in acqs}
    if missing:
        return Response({"detail": f"Unknown inbox entries: {sorted(missing)}"}, status=404)
    if data["action"] == "assign":
        return _do_assign(request, acqs, data)
    if _flag(request, "dry_run"):
        items = [
            {"acquisition_id": a.id, "label": a.evidence_item.label, "title": a.evidence_item.title,
             "original_filename": a.original_filename, "intake_status": services.entry_for(a).intake_status,
             "action": f"set_{data['status']}", "warnings": []}
            for a in acqs
        ]
        return Response({"dry_run": True, "items": items, "count": len(items)})
    with transaction.atomic():
        for a in acqs:
            services.set_status(a, data["status"], request.user)
    return Response({"dry_run": False, "count": len(acqs)})


class InboxImportForm(serializers.Serializer):
    files = serializers.ListField(child=serializers.FileField(), min_length=1, max_length=50)
    request_id = serializers.RegexField(REQUEST_ID_RE)
    source_type = serializers.ChoiceField(ImportBatch.SourceType.choices, default=ImportBatch.SourceType.UPLOAD)
    method = serializers.ChoiceField(Acquisition.Method.choices, default=Acquisition.Method.OTHER)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    received_on = serializers.DateField(required=False, allow_null=True, default=None)
    # "correspondence": every file goes to the correspondence inbox (a PDF or Word file is filed as a letter).
    # Otherwise emails and mailboxes still go there, and other files to the evidence inbox.
    placed_in = serializers.ChoiceField(["", CORRESPONDENCE], required=False, default="")


@api_view(["POST"])
@parser_classes([MultiPartParser])
def inbox_import(request: Request) -> Response:
    """Add files to the inbox without assigning a proceeding (one batch, idempotent per request_id)."""
    from caseorg_core.correspondence.services import ingest
    form = InboxImportForm(data={**request.data.dict(), "files": request.FILES.getlist("files")})
    form.is_valid(raise_exception=True)
    data = form.validated_data
    batch, created = ImportBatch.objects.get_or_create(
        request_id=data["request_id"],
        defaults={
            "source_type": data["source_type"],
            "initiated_by": request.user,
            "manifest": [{"name": f.name, "size": f.size} for f in data["files"]],
            "counts": {"files": len(data["files"])},
        },
    )
    results, failed = [], []
    for i, upload in enumerate(data["files"]):
        try:
            res = import_file(
                user=request.user, stream=upload, filename=upload.name, proceeding=None,
                request_id=f"{data['request_id'][:56]}-{i}", batch=batch,
                meta=ImportMeta(method=data["method"], received_from=data["received_from"],
                                received_on=data["received_on"]),
                area=data["placed_in"], area_by_kind=None if data["placed_in"] else MAIL_AREAS,
            )
            item = res.acquisition.evidence_item
            if item.area == CORRESPONDENCE and res.version.kind not in MAIL_AREAS:
                ingest.file_as_letter(item)
            results.append({"name": upload.name, "label": res.acquisition.evidence_item.label,
                            "acquisition_id": res.acquisition.id, "replayed": res.replayed,
                            "duplicate_elsewhere": res.duplicate_elsewhere})
        except (UnsupportedFile, UploadTooLarge, NoLabelBlock) as exc:
            failed.append({"name": upload.name, "detail": str(exc)})
    batch.counts = {**batch.counts, "imported": batch.entries.count(), "failed": len(failed)}
    batch.status = (
        ImportBatch.Status.COMPLETE if not failed
        else ImportBatch.Status.FAILED if not results else ImportBatch.Status.PARTIAL
    )
    batch.save(update_fields=["counts", "status"])
    return Response({"batch": batch.id, "results": results, "failed": failed}, status=201 if created else 200)
