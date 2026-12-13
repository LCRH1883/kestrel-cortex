"""REST API for proceeding-scoped tasks."""

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import services
from .models import Task


class TaskIn(serializers.Serializer):
    title = serializers.CharField(max_length=300)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(Task.Status.choices, required=False, default=Task.Status.TODO)
    priority = serializers.ChoiceField(Task.Priority.choices, required=False, default=Task.Priority.NORMAL)
    due_date = serializers.DateField(required=False, allow_null=True, default=None)
    assignee = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")

    source_kind = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    source_label = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    source_url = serializers.CharField(max_length=400, required=False, allow_blank=True, default="")

    claim_local_id = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    evidence_label = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    draft_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    comment_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    correspondence_label = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    rationale = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_title(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Title cannot be blank.")
        return cleaned

    def validate_rationale(self, value: str) -> str:
        return value.strip()


def rationale_problem(status: str, rationale: str, *, gap_task: bool) -> str | None:
    """Not pursued always needs a reason; a gap task deferred (waiting) needs one too."""
    if rationale:
        return None
    if status == Task.Status.NOT_PURSUED:
        return "Say why this is not pursued."
    if gap_task and status == Task.Status.WAITING:
        return "Say why this is deferred."
    return None


@api_view(["GET", "POST"])
def task_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)

    if request.method == "POST":
        form = TaskIn(data=request.data)
        form.is_valid(raise_exception=True)
        problem = rationale_problem(form.validated_data["status"], form.validated_data["rationale"], gap_task=False)
        if problem:
            return Response({"rationale": [problem]}, status=400)
        data = services.infer_source_fields(proceeding, form.validated_data, user=request.user)
        completed_at = timezone.now() if data["status"] == Task.Status.DONE else None
        task = Task.objects.create(
            proceeding=proceeding,
            created_by=request.user,
            completed_at=completed_at,
            **data,
        )
        labels = services.source_labels(proceeding, request.user, [task])
        return Response(services.serialize_task(task, labels=labels), status=201)

    qs = services.scoped_tasks(proceeding).select_related("proceeding", "created_by")
    params = request.query_params

    status_param = params.get("status")
    if status_param and status_param != "all":
        if status_param == "open":
            qs = qs.filter(status__in=Task.OPEN_STATUSES)
        elif status_param in Task.Status.values:
            qs = qs.filter(status=status_param)
        else:
            return Response({"detail": f"Invalid status: {status_param}"}, status=400)

    priority_param = params.get("priority")
    if priority_param:
        if priority_param in Task.Priority.values:
            qs = qs.filter(priority=priority_param)
        else:
            return Response({"detail": f"Invalid priority: {priority_param}"}, status=400)

    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(description__icontains=q)
            | Q(source_label__icontains=q)
            | Q(assignee__icontains=q)
        )

    source_kind = (params.get("source_kind") or "").strip()
    if source_kind:
        qs = qs.filter(source_kind=source_kind)

    claim_local_id = (params.get("claim_local_id") or "").strip()
    if claim_local_id:
        qs = qs.filter(claim_local_id=claim_local_id)

    evidence_label = (params.get("evidence_label") or "").strip()
    if evidence_label:
        qs = qs.filter(evidence_label=evidence_label)

    draft_id = (params.get("draft_id") or "").strip()
    if draft_id:
        if not draft_id.isdigit():
            return Response({"detail": "draft_id must be an integer."}, status=400)
        qs = qs.filter(draft_id=int(draft_id))

    correspondence_label = (params.get("correspondence_label") or "").strip()
    if correspondence_label:
        qs = qs.filter(correspondence_label=correspondence_label)

    gap_type = (params.get("gap_type") or "").strip()
    if gap_type:
        if gap_type not in Task.GapType.values:
            return Response({"detail": f"Invalid gap_type: {gap_type}"}, status=400)
        qs = qs.filter(gap_type=gap_type)

    analysis_param = (params.get("analysis") or "").strip().lower()
    if analysis_param in ("1", "true", "yes"):
        qs = qs.exclude(gap_type="")

    overdue_param = (params.get("overdue") or "").strip().lower()
    if overdue_param in ("1", "true", "yes"):
        qs = qs.filter(status__in=Task.OPEN_STATUSES, due_date__lt=timezone.localdate())

    tasks = list(qs.ordered())
    labels = services.source_labels(proceeding, request.user, tasks)
    rows = []
    for task in tasks:
        try:
            links = services.review_links(request.user, proceeding, task)
        except Http404:
            continue  # A source was withdrawn after the list query.
        rows.append(services.serialize_task(task, labels=labels, review_sources=links))
    return Response({
        "counts": services.summary_counts(proceeding),
        "results": rows,
    })


@api_view(["GET", "PATCH", "DELETE"])
def task_detail(request: Request, code: str, task_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    task = get_object_or_404(
        services.scoped_tasks(proceeding).select_related("proceeding", "created_by"),
        pk=task_id,
        proceeding=proceeding,
    )
    links = services.review_links(request.user, proceeding, task)

    if request.method == "GET":
        labels = services.source_labels(proceeding, request.user, [task])
        return Response(services.serialize_task(task, labels=labels, review_sources=links))

    if request.method == "DELETE":
        task.delete()
        return Response({"deleted": task_id})

    form = TaskIn(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    if data.get("anchor_id") or ("evidence_label" in data and data.get("anchor_id", task.anchor_id)):
        # A relink must pass the same visibility and source checks as a new task.
        data.setdefault("anchor_id", task.anchor_id)
        data = services.infer_source_fields(proceeding, data, user=request.user)

    status = data.get("status", task.status)
    rationale = data["rationale"] if "rationale" in data else task.rationale
    if "status" in data or "rationale" in data:
        problem = rationale_problem(status, rationale, gap_task=bool(task.gap_type))
        if problem:
            return Response({"rationale": [problem]}, status=400)

    prev_status = task.status
    for field, value in data.items():
        setattr(task, field, value)

    if "status" in data:
        if task.status == Task.Status.DONE and prev_status != Task.Status.DONE:
            task.completed_at = timezone.now()
        elif task.status != Task.Status.DONE and prev_status == Task.Status.DONE:
            task.completed_at = None

    task.save()
    labels = services.source_labels(proceeding, request.user, [task])
    return Response(services.serialize_task(task, labels=labels, review_sources=links))
