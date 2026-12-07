"""Analysis gaps, gap tasks and the overview dashboard.

- ``GET analysis/gaps?type=&claim=&state=open|tasked|not_pursued|all`` → GapsResponse. Gaps are derived for this
  proceeding at read time (``services.gaps``) and joined with their Task by ``gap_key``. ``state``: ``open``
  (default) = no task yet or an open task; ``tasked`` = an open task; ``not_pursued`` = a task marked not pursued;
  ``all``. ``counts`` are per type over the claim and state filters (not the type filter).
- ``POST analysis/gaps/tasks`` ``{key, title?, priority?, status?, rationale?, due_date?}``: the gap is re-derived
  by key on the server (the client's text is never trusted); an unknown, foreign or hidden key answers the generic
  404; a key that already has a task answers 409 with that task. Updating or closing goes through the tasks API.
- ``GET analysis/overview?compare=&mode=`` → OverviewResponse (``services.overview``).
"""

from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.tasks import services as task_services
from caseorg_core.tasks.models import Task

from .services import gaps as gap_services
from .services.coverage import coverage

NOT_FOUND = "No such record in this proceeding."
STATES = ("open", "tasked", "not_pursued", "all")
MODES = ("union", "strict")


def _not_found() -> Response:
    return Response({"detail": NOT_FOUND}, status=404)


def _bad(message: str, code: str = "invalid") -> Response:
    return Response({"detail": message, "code": code}, status=400)


def _state_ok(state: str, task: Task | None) -> bool:
    if state == "all":
        return True
    if state == "open":
        return task is None or task.status in Task.OPEN_STATUSES
    if state == "tasked":
        return task is not None and task.status in Task.OPEN_STATUSES
    return task is not None and task.status == Task.Status.NOT_PURSUED


@api_view(["GET"])
def gaps(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    q = request.query_params
    state = q.get("state") or "open"
    if state not in STATES:
        return _bad("'state' must be open, tasked, not_pursued or all.")
    gtype = q.get("type") or ""
    if gtype and gtype not in Task.GapType.values:
        return _bad("Unknown gap type.")
    claim = q.get("claim") or None
    if claim and not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim).exists():
        return _not_found()

    from .services.reasoning_flags import load

    r = load(proceeding)
    rows = gap_services.derive_all(proceeding, claim=claim, reasoning=r)
    tasks = {t.gap_key: t for t in Task.objects.filter(proceeding=proceeding).exclude(gap_key="")}
    kept = [(row, tasks.get(row["key"])) for row in rows if _state_ok(state, tasks.get(row["key"]))]
    counts: dict[str, int] = {}
    for row, _ in kept:
        counts[row["type"]] = counts.get(row["type"], 0) + 1
    if gtype:
        kept = [(row, t) for row, t in kept if row["type"] == gtype]
    limit = gap_services.MAX_GAPS
    return Response({
        "rows": [
            gap_services.public_row(row, task_services.gap_task_ref(t) if t else None) for row, t in kept[:limit]
        ],
        "counts": counts,
        "coverage": coverage(proceeding, reasoning=r),
        "truncated": len(kept) > limit,
    })


class GapTaskIn(serializers.Serializer):
    key = serializers.CharField(max_length=120)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    priority = serializers.ChoiceField(Task.Priority.choices, required=False, default=Task.Priority.NORMAL)
    status = serializers.ChoiceField(
        [Task.Status.TODO, Task.Status.WAITING, Task.Status.NOT_PURSUED], required=False, default=Task.Status.TODO
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="")
    due_date = serializers.DateField(required=False, allow_null=True, default=None)


@api_view(["POST"])
def gap_tasks(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    form = GapTaskIn(data=request.data)
    if not form.is_valid():
        return Response(form.errors, status=400)
    d = form.validated_data
    row = gap_services.find(proceeding, d["key"])
    if row is None:
        return _not_found()
    existing = Task.objects.filter(proceeding=proceeding, gap_key=row["key"]).select_related(
        "proceeding", "created_by"
    ).first()
    if existing is not None:
        return _exists(existing)
    rationale = d["rationale"].strip()
    if d["status"] == Task.Status.NOT_PURSUED and not rationale:
        return Response({"rationale": ["Say why this is not pursued."]}, status=400)
    if d["status"] == Task.Status.WAITING and not rationale:
        return Response({"rationale": ["Say why this is deferred."]}, status=400)
    target = row["target"]
    title = d["title"].strip() or gap_services.task_title(row)
    try:
        with transaction.atomic():
            task = Task.objects.create(
                proceeding=proceeding,
                title=title[:300],
                description=row["message"],
                status=d["status"],
                priority=d["priority"],
                due_date=d["due_date"],
                source_kind="analysis",
                source_label=target["label"][:200],
                source_url=target["href"][:400],
                claim_local_id=(row["claim"] or "")[:40],
                gap_type=row["type"],
                gap_key=row["key"],
                target_kind=target["kind"],
                target_id=target["id"],
                rationale=rationale,
                created_by=request.user,
            )
    except IntegrityError:
        existing = Task.objects.filter(proceeding=proceeding, gap_key=row["key"]).first()
        if existing is None:
            raise
        return _exists(existing)
    return Response(task_services.serialize_task(task), status=201)


def _exists(task: Task) -> Response:
    return Response({
        "detail": "A task already exists for this gap.",
        "code": "exists",
        "task": task_services.serialize_task(task),
    }, status=409)


@api_view(["GET"])
def overview(request, code):
    compare = request.query_params.getlist("compare")
    mode = request.query_params.get("mode") or "union"
    if mode not in MODES:
        return _bad("'mode' must be union or strict.")
    if len(compare) > 5:
        return _bad("Compare at most 5 cases.")
    wanted = {code, *compare}
    found = {p.code: p for p in Proceeding.objects.filter(code__in=wanted)}
    if wanted - set(found):
        return _not_found()
    primary = found[code]
    others, seen = [], {code}
    for c in compare:
        if c not in seen:
            seen.add(c)
            others.append(found[c])

    from .services import overview as overview_services

    return Response(overview_services.overview(primary, others, mode=mode))
