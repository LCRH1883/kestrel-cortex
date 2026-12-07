"""Evidence Inbox, Processing Centre and review API (private reviewer views).

The inbox and processing lists are the single local user's private intake
workspace: they list every acquisition, assigned or not. Nothing here is
proceeding-scoped case work; case views keep going through documents.scope.
`GET /items/{label}/review?proceeding=C2` narrows the review history to what
belongs to that proceeding (used by the evidence drawer).
"""

from __future__ import annotations

import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Case, F, IntegerField, Prefetch, ProtectedError, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

from . import policy, services
from .models import (
    ImportBatch,
    InboxEntry,
    ItemTag,
    PrivilegeAssessment,
    Restriction,
    ReviewDecision,
    Tag,
)

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
TRUE = {"1", "true", "yes", "on"}

# Processing Centre vocabulary (E3) mapped from ExtractionRun statuses.
JOB_STATUS = {
    ExtractionRun.Status.PENDING: "queued",
    ExtractionRun.Status.RUNNING: "running",
    ExtractionRun.Status.READY: "succeeded",
    ExtractionRun.Status.NEEDS_REVIEW: "partial",
    ExtractionRun.Status.FAILED: "failed",
    ExtractionRun.Status.UNSUPPORTED: "blocked",
}
JOB_STATUS_LABEL = {
    "queued": "Queued",
    "running": "Running",
    "succeeded": "Succeeded",
    "partial": "Partial",
    "failed": "Failed",
    "blocked": "Blocked",
}
RETRYABLE = {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}


def _flag(request: Request, name: str) -> bool:
    return request.query_params.get(name, "").lower() in TRUE


def _user(u) -> str | None:
    return u.get_username() if u else None


# ---------------------------------------------------------------- inbox


def _latest_runs(pairs: set[tuple[int, int]]) -> dict[tuple[int, int], ExtractionRun]:
    """(item_id, blob_id) -> newest run of that version."""
    if not pairs:
        return {}
    item_ids = {i for i, _ in pairs}
    out: dict[tuple[int, int], ExtractionRun] = {}
    for run in (
        ExtractionRun.objects.filter(version__evidence_item_id__in=item_ids)
        .select_related("version")
        .order_by("version_id", "-generation")
    ):
        key = (run.version.evidence_item_id, run.version.blob_id)
        if key in pairs and key not in out:
            out[key] = run
    return out


def _run_brief(run: ExtractionRun | None) -> dict | None:
    if run is None:
        return None
    status = JOB_STATUS[run.status]
    return {
        "id": run.id,
        "status": status,
        "status_label": JOB_STATUS_LABEL[status],
        "failed_step": run.failed_step,
        "error": run.error,
        "attempts": run.attempts,
        "can_retry": run.status in RETRYABLE,
    }


def _inbox_rows(acquisitions) -> list[dict]:
    acquisitions = list(acquisitions)
    pairs = {(a.evidence_item_id, a.blob_id) for a in acquisitions}
    runs = _latest_runs(pairs)
    versions = {
        (v.evidence_item_id, v.blob_id): v
        for v in DocumentVersion.objects.filter(evidence_item_id__in={i for i, _ in pairs})
    }
    blob_ids = {a.blob_id for a in acquisitions}
    same_blob: dict[int, list[tuple[int, str]]] = {}
    for other in Acquisition.objects.filter(blob_id__in=blob_ids).select_related("evidence_item"):
        same_blob.setdefault(other.blob_id, []).append((other.id, other.evidence_item.label))

    rows = []
    for a in acquisitions:
        item = a.evidence_item
        try:
            entry = a.inbox_entry
        except InboxEntry.DoesNotExist:
            entry = services.entry_for(a)
        grants = [g for g in a.grants.all()]
        version = versions.get((a.evidence_item_id, a.blob_id))
        flags = policy.flags_for(None, item)
        codes = {f["code"] for f in flags}
        rows.append(
            {
                "id": a.id,
                "label": item.label,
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
                "kind": version.kind if version else None,
                "version": version.number if version else None,
                "size": a.blob.size,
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
    """?status=a,b &source=<method> &received_from= &batch= &q= &kind= &age=1d|7d|30d|older30
    &has_failed_jobs=1 &needs_privilege_review=1 &no_case=1 &duplicates=1"""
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
    if _flag(request, "no_case"):
        qs = qs.exclude(grants__status=UseGrant.Status.APPROVED)

    rows = _inbox_rows(qs[:1000])
    if _flag(request, "has_failed_jobs"):
        rows = [r for r in rows if r["processing"] and r["processing"]["status"] in {"failed", "partial", "blocked"}]
    if _flag(request, "needs_privilege_review"):
        rows = [r for r in rows if r["needs_privilege_review"]]
    if _flag(request, "duplicates"):
        rows = [r for r in rows if r["duplicates"]]

    batches = [
        {"id": b.id, "label": str(b), "source_type": b.source_type, "status": b.status, "counts": b.counts,
         "created_at": b.created_at}
        for b in ImportBatch.objects.all()[:200]
    ]
    counts = {
        s: InboxEntry.objects.filter(intake_status=s).count() for s in InboxEntry.Status.values
    }
    return Response({"results": rows, "total": len(rows), "batches": batches, "status_counts": counts})


class AssignForm(serializers.Serializer):
    proceeding = serializers.SlugField()
    purpose = serializers.ChoiceField(UseGrant.Purpose.choices, default=UseGrant.Purpose.LITIGATION)
    audience = serializers.ChoiceField(UseGrant.Audience.choices, default=UseGrant.Audience.PRIVATE)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    relevance = serializers.ChoiceField(
        ReviewDecision.Relevance.choices, default=ReviewDecision.Relevance.POTENTIALLY_RELEVANT
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="")


def _do_assign(request: Request, acquisitions: list[Acquisition], data: dict) -> Response:
    proceeding = get_object_or_404(Proceeding, code=data["proceeding"])
    if _flag(request, "dry_run"):
        plan = services.plan_assign(acquisitions, proceeding, data["purpose"], data["audience"])
        return Response({"dry_run": True, "proceeding": proceeding.code, "items": plan, "count": len(plan)})
    plan = services.assign(
        acquisitions, proceeding, purpose=data["purpose"], audience=data["audience"], user=request.user,
        basis=data["basis"], relevance=data["relevance"], rationale=data["rationale"],
    )
    return Response({"dry_run": False, "proceeding": proceeding.code, "items": plan, "count": len(plan)})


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
    purpose = serializers.ChoiceField(UseGrant.Purpose.choices, default=UseGrant.Purpose.LITIGATION)
    audience = serializers.ChoiceField(UseGrant.Audience.choices, default=UseGrant.Audience.PRIVATE)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    relevance = serializers.ChoiceField(
        ReviewDecision.Relevance.choices, default=ReviewDecision.Relevance.POTENTIALLY_RELEVANT
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(InboxEntry.Status.choices, required=False)

    def validate(self, attrs):
        if attrs["action"] == "assign" and not attrs.get("proceeding"):
            raise serializers.ValidationError({"proceeding": "Choose a proceeding"})
        if attrs["action"] == "status" and not attrs.get("status"):
            raise serializers.ValidationError({"status": "Choose a status"})
        return attrs


@api_view(["POST"])
def inbox_bulk(request: Request) -> Response:
    """Bulk assign or status change for selected copies. ?dry_run=1 lists affected items."""
    form = BulkForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    acqs = list(_inbox_queryset().filter(pk__in=data["ids"]).order_by("created_at"))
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


@api_view(["POST"])
@parser_classes([MultiPartParser])
def inbox_import(request: Request) -> Response:
    """Add files to the inbox without assigning a proceeding (one batch, idempotent per request_id)."""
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
            )
            results.append({"name": upload.name, "label": res.acquisition.evidence_item.label,
                            "acquisition_id": res.acquisition.id, "replayed": res.replayed,
                            "duplicate_elsewhere": res.duplicate_elsewhere})
        except (UnsupportedFile, UploadTooLarge) as exc:
            failed.append({"name": upload.name, "detail": str(exc)})
    batch.counts = {**batch.counts, "imported": batch.entries.count(), "failed": len(failed)}
    batch.status = (
        ImportBatch.Status.COMPLETE if not failed
        else ImportBatch.Status.FAILED if not results else ImportBatch.Status.PARTIAL
    )
    batch.save(update_fields=["counts", "status"])
    return Response({"batch": batch.id, "results": results, "failed": failed}, status=201 if created else 200)


# ---------------------------------------------------------------- processing centre


@api_view(["GET"])
def processing_jobs(request: Request) -> Response:
    """?status=queued|running|succeeded|partial|failed|blocked (comma list) &all=1 includes older generations."""
    runs = ExtractionRun.objects.select_related("version__evidence_item").order_by("-queued_at", "-id")
    if not _flag(request, "all"):
        latest = {}
        for run_id, version_id in runs.order_by("version_id", "-generation").values_list("id", "version_id"):
            latest.setdefault(version_id, run_id)
        runs = runs.filter(id__in=latest.values())
    if status := request.query_params.get("status"):
        wanted = set(status.split(","))
        runs = runs.filter(status__in=[raw for raw, mapped in JOB_STATUS.items() if mapped in wanted])
    rows = []
    for run in runs[:1000]:
        v = run.version
        status = JOB_STATUS[run.status]
        rows.append(
            {
                "id": run.id,
                "label": v.evidence_item.label,
                "title": v.evidence_item.title,
                "version": v.number,
                "original_name": v.original_name,
                "kind": v.kind,
                "generation": run.generation,
                "profile": run.profile,
                "status": status,
                "status_label": JOB_STATUS_LABEL[status],
                "raw_status": run.status,
                "failed_step": run.failed_step,
                "error": run.error,
                "attempts": run.attempts,
                "page_count": run.page_count,
                "queued_at": run.queued_at,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "can_retry": run.status in RETRYABLE,
            }
        )
    return Response(rows)


@api_view(["POST"])
def processing_retry(request: Request, run_id: int) -> Response:
    run = get_object_or_404(ExtractionRun, pk=run_id)
    newest = run.version.extraction_runs.order_by("-generation").first()
    if newest.id != run.id:
        return Response({"detail": "A newer run exists for this version; retry that one."}, status=409)
    if run.status not in RETRYABLE:
        return Response({"detail": "Only failed or partial processing can be retried."}, status=409)
    new_run = jobs.retry(run)
    return Response({"id": new_run.id, "status": JOB_STATUS[new_run.status]}, status=202)


# ---------------------------------------------------------------- decisions


def _item(label: str) -> EvidenceItem:
    return get_object_or_404(EvidenceItem, label=label)


def _proceeding_for(item: EvidenceItem, code: str | None) -> Proceeding | None:
    """A decision scoped to a proceeding requires the item to be in that proceeding
    (review mode: sealed items still count)."""
    if not code:
        return None
    proceeding = get_object_or_404(Proceeding, code=code)
    scope.item_or_404(proceeding, item.label, review_mode=True)
    return proceeding


def _version(item: EvidenceItem, number: int | None) -> DocumentVersion | None:
    if number is None:
        return None
    return get_object_or_404(DocumentVersion, evidence_item=item, number=number)


class DecisionForm(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(required=False, allow_null=True, default=None)
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)
    purpose = serializers.CharField(required=False, allow_blank=True, max_length=40, default="")
    relevance = serializers.ChoiceField(ReviewDecision.Relevance.choices)
    rationale = serializers.CharField(required=False, allow_blank=True, default="")


def _decision_json(d: ReviewDecision) -> dict:
    return {
        "id": d.id,
        "version": d.version.number if d.version else None,
        "proceeding": d.proceeding.code if d.proceeding else None,
        "purpose": d.purpose,
        "relevance": d.relevance,
        "relevance_label": d.get_relevance_display(),
        "rationale": d.rationale,
        "reviewer": _user(d.reviewer),
        "reviewed_at": d.reviewed_at,
        "supersedes": d.supersedes_id,
        "current": _is_current(d),
    }


def _is_current(row) -> bool:
    try:
        row.superseded_by
    except type(row).DoesNotExist:
        return True
    return False


@api_view(["POST"])
def review_decisions(request: Request) -> Response:
    form = DecisionForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _item(d["label"])
    decision = services.record_decision(
        item=item, user=request.user, relevance=d["relevance"], version=_version(item, d["version"]),
        proceeding=_proceeding_for(item, d["proceeding"]), purpose=d["purpose"], rationale=d["rationale"],
    )
    return Response(_decision_json(decision), status=201)


class AssessmentForm(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(required=False, allow_null=True, default=None)
    acquisition = serializers.IntegerField(required=False, allow_null=True, default=None)
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)
    state = serializers.ChoiceField(PrivilegeAssessment.State.choices)
    grounds = serializers.ListField(
        child=serializers.ChoiceField(PrivilegeAssessment.Ground.choices), required=False, default=list
    )
    other_ground = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    private_rationale = serializers.CharField(required=False, allow_blank=True, default="")
    approved_public_description = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if PrivilegeAssessment.Ground.OTHER in attrs["grounds"] and not attrs["other_ground"].strip():
            raise serializers.ValidationError({"other_ground": "Describe the other ground"})
        if attrs["state"] == PrivilegeAssessment.State.ASSERTED and not attrs["grounds"]:
            raise serializers.ValidationError({"grounds": "A privilege claim needs at least one ground"})
        return attrs


def _assessment_json(a: PrivilegeAssessment) -> dict:
    labels = dict(PrivilegeAssessment.Ground.choices)
    return {
        "id": a.id,
        "version": a.version.number if a.version else None,
        "acquisition": a.acquisition_id,
        "proceeding": a.proceeding.code if a.proceeding else None,
        "state": a.state,
        "state_label": a.get_state_display(),
        "grounds": a.grounds,
        "grounds_labels": [labels.get(g, g) for g in a.grounds],
        "other_ground": a.other_ground,
        "private_rationale": a.private_rationale,
        "approved_public_description": a.approved_public_description,
        "reviewer": _user(a.reviewer),
        "reviewed_at": a.reviewed_at,
        "supersedes": a.supersedes_id,
        "current": _is_current(a),
    }


@api_view(["POST"])
def privilege_assessments(request: Request) -> Response:
    form = AssessmentForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _item(d["label"])
    acquisition = None
    if d["acquisition"] is not None:
        acquisition = get_object_or_404(Acquisition, pk=d["acquisition"], evidence_item=item)
    a = services.record_assessment(
        item=item, user=request.user, state=d["state"], grounds=d["grounds"], other_ground=d["other_ground"],
        private_rationale=d["private_rationale"], approved_public_description=d["approved_public_description"],
        version=_version(item, d["version"]), acquisition=acquisition,
        proceeding=_proceeding_for(item, d["proceeding"]),
    )
    return Response(_assessment_json(a), status=201)


class RestrictionForm(serializers.Serializer):
    label = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    acquisition = serializers.IntegerField(required=False, allow_null=True, default=None)
    category = serializers.ChoiceField(Restriction.Category.choices)
    proceedings = serializers.ListField(child=serializers.SlugField(), required=False, default=list)
    audience = serializers.ChoiceField(Restriction.Audience.choices, default=Restriction.Audience.ALL)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    other_text = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    effective_from = serializers.DateField(required=False, allow_null=True, default=None)
    effective_to = serializers.DateField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        if bool(attrs["label"]) == bool(attrs["acquisition"]):
            raise serializers.ValidationError("Give either an item label or one acquisition")
        if attrs["category"] == Restriction.Category.OTHER and not attrs["other_text"].strip():
            raise serializers.ValidationError({"other_text": "Describe the restriction"})
        return attrs


def _restriction_json(r: Restriction) -> dict:
    return {
        "id": r.id,
        "label": (r.item or r.acquisition.evidence_item).label,
        "acquisition": r.acquisition_id,
        "category": r.category,
        "category_label": r.get_category_display(),
        "proceedings": [p.code for p in r.proceedings.all()],
        "audience": r.audience,
        "basis": r.basis,
        "other_text": r.other_text,
        "effective_from": r.effective_from,
        "effective_to": r.effective_to,
        "active": r.active,
        "created_at": r.created_at,
        "created_by": _user(r.created_by),
        "lifted_at": r.lifted_at,
        "lifted_by": _user(r.lifted_by),
        "lift_reason": r.lift_reason,
    }


@api_view(["POST"])
def restrictions(request: Request) -> Response:
    form = RestrictionForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = acquisition = None
    if d["label"]:
        item = _item(d["label"])
    else:
        acquisition = get_object_or_404(Acquisition, pk=d["acquisition"])
    proceedings = [get_object_or_404(Proceeding, code=c) for c in d["proceedings"]]
    with transaction.atomic():
        r = Restriction.objects.create(
            item=item, acquisition=acquisition, category=d["category"], audience=d["audience"],
            basis=d["basis"], other_text=d["other_text"], effective_from=d["effective_from"],
            effective_to=d["effective_to"], created_by=request.user,
        )
        r.proceedings.set(proceedings)
    return Response(_restriction_json(r), status=201)


@api_view(["POST"])
def restriction_lift(request: Request, restriction_id: int) -> Response:
    r = get_object_or_404(Restriction, pk=restriction_id, active=True)
    r.active = False
    r.lifted_at = timezone.now()
    r.lifted_by = request.user
    r.lift_reason = str(request.data.get("reason", ""))[:2000]
    r.save()
    return Response(_restriction_json(r))


# ---------------------------------------------------------------- item review (private)


@api_view(["GET"])
def item_review(request: Request, label: str) -> Response:
    """Private reviewer view of one item: decisions, privilege, restrictions, tags, family.
    ?proceeding=C2 limits it to that proceeding (and 404s if the item is not there)."""
    item = _item(label)
    code = request.query_params.get("proceeding")
    proceeding = None
    if code:
        proceeding = get_object_or_404(Proceeding, code=code)
        scope.item_or_404(proceeding, label, review_mode=True)

    def in_scope(qs):
        return qs.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding)) if proceeding else qs

    acquisitions = item.acquisitions.select_related("origin_proceeding").prefetch_related(
        Prefetch("grants", queryset=UseGrant.objects.select_related("proceeding"))
    )
    if proceeding:
        acquisitions = acquisitions.filter(id__in=scope.visible_acquisitions(proceeding, review_mode=True))

    decisions = in_scope(item.review_decisions.select_related("version", "proceeding", "reviewer"))
    assessments = in_scope(
        item.privilege_assessments.select_related("version", "proceeding", "reviewer")
    )
    restr = Restriction.objects.filter(
        Q(item=item) | Q(acquisition__evidence_item=item)
    ).select_related("item", "acquisition__evidence_item", "created_by", "lifted_by").prefetch_related("proceedings")
    if proceeding:
        restr = restr.filter(Q(proceedings=None) | Q(proceedings=proceeding)).distinct()
    tags = in_scope(item.item_tags.select_related("tag", "proceeding"))

    destinations = {}
    if proceeding:
        for dest in (policy.UI, policy.LOCAL_AI, policy.HOSTED_AI, policy.EXPORT_PRIVATE, policy.EXPORT_SHARED):
            dec = policy.decide(request.user, proceeding, item=item, destination=dest)
            destinations[dest] = {"allowed": dec.allowed, "reason_code": dec.reason_code}

    family = policy.family_members(item)
    return Response(
        {
            "item": {"label": item.label, "title": item.title, "is_synthetic": item.is_synthetic},
            "proceeding": proceeding.code if proceeding else None,
            "flags": policy.flags_for(None, item) if proceeding is None else _review_flags(proceeding, item),
            "destinations": destinations,
            "versions": [
                {"number": v.number, "original_name": v.original_name, "kind": v.kind}
                for v in (scope.visible_versions(proceeding, item, review_mode=True) if proceeding else item.versions.all())
            ],
            "acquisitions": [
                {
                    "id": a.id,
                    "original_filename": a.original_filename,
                    "method_label": a.get_method_display(),
                    "received_from": a.received_from,
                    "intake_status": services.entry_for(a).intake_status,
                    "grants": [
                        {"proceeding": g.proceeding.code, "purpose": g.purpose, "audience": g.audience,
                         "status": g.status}
                        for g in a.grants.all()
                        if proceeding is None or g.proceeding_id == proceeding.id
                    ],
                }
                for a in acquisitions
            ],
            "relevance": [_decision_json(d) for d in decisions],
            "privilege": [_assessment_json(a) for a in assessments],
            "restrictions": [_restriction_json(r) for r in restr],
            "tags": [
                {"id": t.id, "tag_id": t.tag_id, "name": t.tag.name, "color": t.tag.color,
                 "proceeding": t.proceeding.code if t.proceeding else None}
                for t in tags
            ],
            # Family names are only listed in full private review; in a proceeding only
            # members visible there are named.
            "family": _family_for(family, proceeding),
        }
    )


def _review_flags(proceeding: Proceeding, item: EvidenceItem) -> list[dict]:
    d = policy._decide(proceeding, item=item, destination=policy.REVIEW)
    return [{"code": f, "label": policy.FLAG_LABELS.get(f, f)} for f in d.flags]


def _family_for(family: dict, proceeding: Proceeding | None) -> dict:
    if proceeding is None:
        return family
    visible = set(scope.visible_items(proceeding).values_list("label", flat=True))
    out = {}
    for key in ("parents", "children"):
        members = family[key]
        out[key] = [m for m in members if m["label"] in visible]
        out[f"{key}_hidden"] = len(members) - len(out[key])
    return out


# ---------------------------------------------------------------- tags


class TagForm(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "color", "description"]


@api_view(["GET", "POST"])
def tags(request: Request) -> Response:
    if request.method == "POST":
        form = TagForm(data=request.data)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data, status=201)
    return Response(TagForm(Tag.objects.all(), many=True).data)


@api_view(["PATCH", "DELETE"])
def tag_detail(request: Request, tag_id: int) -> Response:
    tag = get_object_or_404(Tag, pk=tag_id)
    if request.method == "DELETE":
        try:
            tag.delete()
        except ProtectedError:
            return Response({"detail": "This tag is still applied to items; remove it from them first."}, status=409)
        return Response(status=204)
    form = TagForm(tag, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    form.save()
    return Response(form.data)


class ItemTagForm(serializers.Serializer):
    tag = serializers.IntegerField(required=False, allow_null=True, default=None)
    name = serializers.CharField(required=False, allow_blank=True, max_length=60, default="")
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)

    def validate(self, attrs):
        if not attrs["tag"] and not attrs["name"].strip():
            raise serializers.ValidationError("Choose a tag or type a new one")
        return attrs


@api_view(["POST"])
def item_tags(request: Request, label: str) -> Response:
    form = ItemTagForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _item(label)
    proceeding = _proceeding_for(item, d["proceeding"])
    if d["tag"]:
        tag = get_object_or_404(Tag, pk=d["tag"])
    else:
        tag, _ = Tag.objects.get_or_create(name=d["name"].strip())
    it, created = ItemTag.objects.get_or_create(
        item=item, tag=tag, proceeding=proceeding, defaults={"added_by": request.user}
    )
    return Response(
        {"id": it.id, "tag_id": tag.id, "name": tag.name, "color": tag.color,
         "proceeding": proceeding.code if proceeding else None},
        status=201 if created else 200,
    )


@api_view(["DELETE"])
def item_tag_detail(request: Request, label: str, item_tag_id: int) -> Response:
    it = get_object_or_404(ItemTag, pk=item_tag_id, item__label=label)
    it.delete()
    return Response(status=204)
