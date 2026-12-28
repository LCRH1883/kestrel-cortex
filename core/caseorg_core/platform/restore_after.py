"""The restored database, just after it took the app's name: bring it up to this version and make it a copy of its own.

Runs before the app is started again. Anything that fails here puts the old database back (``restore_plan``).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions

from . import backups, upgrade, version
from .backups import BackupError
from .models import BackupRecord, BackupRestore, BackupSchedule
from .restore_work import Plan

RECORD_FIELDS = [f.attname for f in BackupRecord._meta.concrete_fields if f.name != "id"]


def saved_backups() -> dict:
    """Settings → Backups as it is now, read from the present database before the swap: the list and the choices."""
    return {"records": list(BackupRecord.objects.order_by("id").values(*RECORD_FIELDS)),
            "schedule": BackupSchedule.objects.filter(pk=1).values().first()}


def bring_up_to_date() -> None:
    result = upgrade.run_upgrade()
    if result.code != upgrade.OK:
        raise BackupError(f"The restored copy could not be brought up to this version of the app: {result.message}")
    if version.schema_state()["status"] != version.UP_TO_DATE:
        raise BackupError("The restored copy is not up to date with this version of the app.")


def _own_identity() -> None:
    """Always a new sync identity, and no server token: also for a backup that never recorded which database it was."""
    from caseorg_core.sync import clone
    from caseorg_core.sync.models import Replica

    if clone.check_copied_database() != "new_identity":
        clone.issue_fresh_identity(Replica.objects.get(pk=1), clone.database_fingerprint() or "")


def _end_access() -> tuple[int, int]:
    from caseorg_core.ai.models import McpToken

    return (Session.objects.all().delete()[0],
            McpToken.objects.filter(revoked_at__isnull=True).update(revoked_at=timezone.now()))


def _keep_backups(saved: dict) -> None:
    """Settings → Backups as it was a moment ago: backups made since are listed again, removed ones are not, and the
    folder, the times and how many to keep stay as chosen. An older choice could stop backups or remove some."""
    records = saved["records"]
    if schedule := saved["schedule"]:
        BackupSchedule.objects.update_or_create(pk=1, defaults={k: v for k, v in schedule.items() if k != "id"})
        backups.sync_django_q_schedule(BackupSchedule.load())
    BackupRecord.objects.exclude(stamp__in=[r["stamp"] for r in records]).delete()
    known = set(BackupRecord.objects.values_list("stamp", flat=True))
    people = set(get_user_model().objects.values_list("pk", flat=True))
    for record in records:
        if record["stamp"] in known:
            continue
        if record["created_by_id"] not in people:
            record = {**record, "created_by_id": None}
        row = BackupRecord.objects.create(**record)
        BackupRecord.objects.filter(pk=row.pk).update(created_at=record["created_at"])


def _counts(plan: Plan, vault: dict) -> dict:
    found = plan.comparison
    return {"kinds": found["kinds"], "marks_lost": len(found["marks_lost"]), "erased_cases": found["erased"]["cases"],
            "erased_items": found["erased"]["items"], "files": vault,
            "was_paired": found["unsent"] is not None}


def finish(plan: Plan, saved: dict, vault: dict, *, username: str) -> None:
    from caseorg_core.sync import restored
    from caseorg_core.sync.models import SyncDevice

    bring_up_to_date()
    if SyncDevice.objects.exists():
        raise BackupError("Other computers sync with the restored copy.")
    with transaction.atomic():
        restored.mark_restored()
        _own_identity()
        sessions, tokens = _end_access()
        _keep_backups(saved)
        user = get_user_model().objects.filter(username=username).first()  # may be newer than the backup
        counts = _counts(plan, vault)
        BackupRestore.objects.create(
            backup_stamp=plan.stamp, backup_made_at=plan.made_at, safety_stamp=plan.safety_stamp, counts=counts,
            marks_lost=plan.comparison["marks_lost"],
            erased_back=[{"model": e["model"], "uuid": e["uuid"]} for e in plan.comparison["erased"]["named"]],
            done_by=user)
        audit.record(user, actions.BACKUP_RESTORED, target=("backup", "", plan.stamp or "file"),
                     **({} if user else {"actor_label": username}),
                     detail={"safety_backup": plan.safety_stamp, "files_added": vault["added"], "sessions_ended": sessions,
                             "tokens_ended": tokens, "marks_lost": counts["marks_lost"],
                             "erased_back": counts["erased_cases"] + counts["erased_items"]})
