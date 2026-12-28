"""Case stages: the default lanes, customising them, and moving a case between them (recorded in the activity log).

Stages are seeded on first use. Nothing is deleted: a stage the owner no longer wants is hidden; cases in a hidden
stage show under "No stage" on the board until moved.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions

from .models import CaseStage, Proceeding

DEFAULT_STAGES = ("New", "Active", "Waiting", "Closed")  # the owner's starting lanes; rename, hide or add more


class StageError(ValueError):
    pass


def ensure_defaults() -> None:
    if CaseStage.objects.exists():
        return
    with transaction.atomic():
        for position, name in enumerate(DEFAULT_STAGES, start=1):
            CaseStage.objects.get_or_create(name=name, defaults={"position": position})


def stage_payload(stage: CaseStage) -> dict:
    return {"id": stage.id, "name": stage.name, "position": stage.position, "hidden": stage.hidden}


def list_stages() -> list[dict]:
    ensure_defaults()
    return [stage_payload(s) for s in CaseStage.objects.all()]


def _clean_name(raw, *, exclude: CaseStage | None = None) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise StageError("Give the stage a name.")
    if len(name) > 60:
        raise StageError("A stage name must be at most 60 characters.")
    qs = CaseStage.objects.filter(name__iexact=name)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    if qs.exists():
        raise StageError("There is already a stage with that name.")
    return name


def add_stage(name, user) -> CaseStage:
    ensure_defaults()
    name = _clean_name(name)
    last = CaseStage.objects.order_by("-position").values_list("position", flat=True).first() or 0
    stage = CaseStage.objects.create(name=name, position=last + 1)
    audit.record(user, actions.CASE_STAGES_CHANGED, target=("cases.casestage", stage.id, stage.name),
                 detail={"change": "added"})
    return stage


def update_stage(stage: CaseStage, data: dict, user) -> CaseStage:
    detail: dict = {}
    if "name" in data:
        name = _clean_name(data["name"], exclude=stage)
        if name != stage.name:
            detail["renamed_from"] = stage.name
            stage.name = name
    if "hidden" in data:
        if not isinstance(data["hidden"], bool):
            raise StageError("hidden must be true or false.")
        if data["hidden"] != stage.hidden:
            detail["hidden"] = data["hidden"]
            stage.hidden = data["hidden"]
    if detail:
        stage.save()
        audit.record(user, actions.CASE_STAGES_CHANGED, target=("cases.casestage", stage.id, stage.name),
                     detail={"change": "edited", **detail})
    return stage


@transaction.atomic
def reorder(ids, user) -> list[dict]:
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) or len(set(ids)) != len(ids):
        raise StageError("ids must be a list of stage ids, each once.")
    stages = {s.id: s for s in CaseStage.objects.select_for_update()}
    if set(ids) != set(stages):
        raise StageError("List every stage once.")
    for position, sid in enumerate(ids, start=1):
        if stages[sid].position != position:
            CaseStage.objects.filter(pk=sid).update(position=position)
    audit.record(user, actions.CASE_STAGES_CHANGED, target=("cases.casestage", "", "Stage order"),
                 detail={"change": "reordered", "order": [stages[i].name for i in ids]})
    return [stage_payload(s) for s in CaseStage.objects.all()]


@transaction.atomic
def move_case(proceeding: Proceeding, stage_id, user) -> Proceeding:
    """Change only the case's stage. ``stage_id`` None takes it off the board's lanes ("No stage")."""
    if stage_id is not None and not isinstance(stage_id, int):
        raise StageError("stage must be a stage id or null.")
    stage = None
    if stage_id is not None:
        stage = CaseStage.objects.filter(pk=stage_id).first()
        if stage is None:
            raise StageError("That stage no longer exists.")
    before = proceeding.stage
    if (before.id if before else None) == (stage.id if stage else None):
        return proceeding
    proceeding.stage = stage
    proceeding.save(update_fields=["stage"])
    audit.record(user, actions.CASE_STAGE_CHANGED, target=proceeding, proceeding=proceeding,
                 detail={"from": before.name if before else "No stage", "to": stage.name if stage else "No stage"})
    return proceeding
