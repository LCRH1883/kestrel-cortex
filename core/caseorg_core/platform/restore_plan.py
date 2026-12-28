"""Restoring a backup without ever being without a working copy (desktop app only).

1. ``prepare`` checks the backup from start to end, unpacks its database beside the present one and compares the two.
   Nothing the app uses is touched. The result is a ``Plan``.
2. ``run`` needs the word RESTORE from the owner and a plan that still fits: any change to the data since makes it
   expire. Then, in this order:
   the app's services stop; a safety backup is made and read back; the two databases change names in one step; missing
   evidence files are added (never replaced or removed); the restored copy is brought up to this version, gets a sync
   identity of its own without the server's token, and every session and AI agent token ends; the services start.
3. Until they have started, the old database is kept. Whatever fails, it gets its name back and the services start on
   it. Files already added stay: the vault only ever gains files.
4. After a crash, ``recover`` (before the app starts) finds the same plan and does the same.

Undoing a restore is restoring the safety backup. A restore does not undo what reached the office server: once paired
again, sync brings later changes back.

The window is Settings → Backups (``restore_api``); the desktop app runs ``manage.py restore_backup`` and stops and starts
its services when that asks (``restore_shell``). ``at_start`` runs before every start of the app (``manage.py upgrade``).
The older command ``restore`` is separate and works as before.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import shutil
import tarfile
import tempfile
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Protocol

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import Sum

from caseorg_core.documents.models import Blob

from . import (
    access, backup_check, backups, damaged_evidence, files, restore_after, restore_compare, restore_databases as databases, restore_vault,
    restore_work, tools, upgrade, version,
)
from .backups import BackupError
from .models import BackupRecord
from .restore_work import FINISHED, READY, SWAPPING, Plan

WORD = "RESTORE"
GO_SECONDS = 180  # from typing the word to the app's command starting
CLOSING_SECONDS = 5  # a program that was just stopped may need a moment to leave the database


class PlanExpired(BackupError):
    """Something changed after the comparison: compare again."""


class RestoreFailed(BackupError):
    """The restore was undone; the old copy is in use again."""


class Cancelled(BackupError):
    """The owner stopped the comparison."""


class DamagedEvidence(BackupError):
    """Evidence files here do not match their fingerprints, so a safety backup would not be good."""

    def __init__(self, count: int):
        self.count = count
        one = count == 1
        super().__init__(f"{count} evidence {'file' if one else 'files'} on this computer {'does' if one else 'do'} not match "
                         f"{'its fingerprint' if one else 'their fingerprints'}, so no good safety backup could be made. "
                         f"Nothing was restored. Settings › Diagnostics shows which {'file' if one else 'files'}.")


class Services(Protocol):
    """The parts of the app that use the database. ``start`` returns once they work, and raises if they do not."""

    def stop(self) -> None: ...

    def start(self) -> None: ...


# --------------------------------------------------------------------------- may it be done here?


def refuse_here(user) -> None:
    if not access.can(user, access.RESTORE_BACKUP):
        raise BackupError("Only the owner can restore a backup.")
    if version.EDITION != "desktop" or os.environ.get("POSTGRES_APP_USER"):
        raise BackupError("On the office server, a backup is restored by the person who runs the server.")
    if not databases.may_swap():
        raise BackupError("The app's database account may not create and rename databases, so a backup cannot be restored here.")


def refuse_syncing(database: str) -> None:
    if restore_compare.syncs_others(database):
        raise BackupError("Other computers sync with this copy, so a backup cannot be restored from inside the app.")


# --------------------------------------------------------------------------- 1. check, 2. compare


def _refuse_unfinished() -> None:
    plan = restore_work.load()
    if plan and plan.state != READY:
        raise BackupError("An earlier restore did not finish. Restart the app first.")
    if databases.names()[2] in databases.oids():
        raise BackupError("An older copy of the database from an earlier restore is still here. Restart the app first.")
    if upgrade.pending_restore_point() or version.schema_state()["status"] != version.UP_TO_DATE:
        raise BackupError("An update of the app's data did not finish. Finish it first.")


def _free_space(archive: Path) -> None:
    """Room for everything the whole restore will write, asked for before anything is written."""
    with tarfile.open(archive, "r|gz") as tar:
        dump = next((m.size for m in tar if m.name == "db.dump"), 0)
    with connection.cursor() as cur:
        cur.execute("SELECT pg_database_size(current_database())")
        present = cur.fetchone()[0]
    evidence = Blob.objects.aggregate(n=Sum("size"))["n"] or 0
    needs = [(restore_work.folder(), dump), (Path(settings.VAULT_DIR), restore_vault.missing_bytes(archive)),
             (Path(tempfile.gettempdir()), present + evidence), (backups.backup_root(), present + evidence)]
    if folder := databases.data_folder():
        needs.append((folder, max(present, 8 * dump)))
    disks: dict[int, list] = defaultdict(lambda: [0, None])
    for path, size in needs:
        disk = disks[path.stat().st_dev]
        disk[0], disk[1] = disk[0] + size, path
    for size, path in disks.values():
        if shutil.disk_usage(path).free < size + backup_check.SPARE_BYTES:
            raise backup_check.NotGood("no_space", f"There is not enough free space to restore this backup: about "
                                       f"{(size + backup_check.SPARE_BYTES) // 10**6 + 1} MB are needed. Nothing was changed.")


def _unpack(archive: Path) -> int:
    """The backup's database, unpacked beside the present one and counted. Returns its number."""
    dump = restore_work.folder() / "db.dump"
    try:
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                if member.name == "db.dump":
                    with dump.open("wb") as out:
                        shutil.copyfileobj(tar.extractfile(member), out, backup_check.CHUNK)
                    break
        facts = backup_check.dump_facts(dump)
        upgrade.check_restore_tool(connection.pg_version)
        oid = databases.make_copy(dump)
    finally:
        files.remove(dump)
    if restore_compare.counts(databases.names()[1]) != facts["counts"]:
        raise backup_check.NotGood("damaged", backup_check.DAMAGED, "counts")
    return oid


def _undamaged_evidence() -> None:
    if count := damaged_evidence.check():
        raise DamagedEvidence(count)


def prepare(source: BackupRecord | Path, *, user, step: Callable[[str], None] = lambda name: None) -> Plan:
    """Steps 1 and 2. Replaces an earlier plan that was not carried out. ``step`` hears "backup", "evidence", "unpack" and
    "compare" as each begins, and may raise ``Cancelled``."""
    refuse_here(user)
    record = source if isinstance(source, BackupRecord) else None
    archive = backups.resolve_archive_path(record) if record else Path(source).resolve()
    if archive is None or not archive.is_file():
        raise BackupError("The backup file is no longer on the disk.")
    with databases.only_one():
        _refuse_unfinished()
        present, copy, _ = databases.names()
        refuse_syncing(present)
        discard()
        try:
            restore_work.folder().mkdir(parents=True, mode=0o700)
            step("backup")
            checked = backup_check.check_archive(archive, record.sha256 if record else "")
            _free_space(archive)
            step("evidence")
            _undamaged_evidence()
            step("unpack")
            marker = restore_compare.marker(present)
            oid = _unpack(archive)
            refuse_syncing(copy)
            step("compare")
            plan = Plan(
                id=uuid.uuid4().hex, state=READY, source=str(archive), stamp=record.stamp if record else "",
                sha256=backups._sha256_file(archive), made_at=str(checked["made_at"] or ""),
                version=str(checked["version"] or ""), app_version=version.APP_VERSION,
                present_oid=databases.oids()[present], copy_oid=oid, marker=marker,
                comparison={**restore_compare.compare(present, copy, user=user), "files_away": checked["files_away"],
                            "files_missing": checked["files_missing"]})
            step("done")
            restore_work.save(plan)
            return plan
        except BaseException as exc:
            discard()
            if isinstance(exc, (backup_check.NotGood, tools.ToolMissing, upgrade.UpgradeError)):
                raise BackupError(str(exc)) from exc
            raise


def discard() -> None:
    """Forget a plan that was not carried out, with its unpacked copy."""
    plan = restore_work.load()
    if plan and plan.state != READY:
        raise BackupError("A restore is under way.")
    databases.drop(databases.names()[1])
    restore_work.clear()


# --------------------------------------------------------------------------- 3. the word


def _worded(plan_id: str, typed: str, user) -> Plan:
    refuse_here(user)
    if typed != WORD:
        raise BackupError(f"Type {WORD} to restore. Nothing was changed.")
    plan = restore_work.load()
    if plan is None or plan.id != plan_id or plan.state != READY:
        raise PlanExpired("This comparison is no longer there. Compare again. Nothing was changed.")
    _still_fits(plan)
    return plan


def confirm(plan_id: str, typed: str, *, user) -> str:
    """The signed-in owner typed the word. Returns a key, good once and for a short time, that lets the app's own command
    (``run_confirmed``) carry the plan out in the owner's name."""
    with databases.only_one():
        plan, key = _worded(plan_id, typed, user), secrets.token_urlsafe(32)
        plan.go = {"key": hashlib.sha256(key.encode()).hexdigest(), "until": time.time() + GO_SECONDS,
                   "user": user.get_username()}
        restore_work.save(plan)
        return key


def run_confirmed(plan_id: str, typed: str, key: str, *, services: Services) -> dict:
    """``run`` for the app's command, which nobody is signed in to."""
    plan = restore_work.load()
    go = plan.go if plan else {}
    if not go or not hmac.compare_digest(go["key"], hashlib.sha256(key.encode()).hexdigest()) or time.time() > go["until"]:
        raise PlanExpired("The restore was not confirmed in time. Compare again. Nothing was changed.")
    plan.go = {}  # good once
    restore_work.save(plan)
    user = get_user_model().objects.filter(username=go["user"]).first()
    return run(plan_id, typed, user=user, services=services)


def _fitting(plan_id: str, typed: str, user) -> Plan:
    plan = _worded(plan_id, typed, user)
    archive = Path(plan.source)
    if not archive.is_file() or backups._sha256_file(archive) != plan.sha256:
        raise PlanExpired("The backup file is gone or has changed since the comparison. Nothing was changed.")
    return plan


def _still_fits(plan: Plan) -> None:
    present, copy, _ = databases.names()
    now = databases.oids()
    if (plan.app_version != version.APP_VERSION or now.get(copy) != plan.copy_oid or now.get(present) != plan.present_oid
            or restore_compare.marker(present) != plan.marker):
        raise PlanExpired("Something changed since the comparison. Compare again. Nothing was changed.")


# --------------------------------------------------------------------------- 4. to 7.


def _safety_backup(user) -> str:
    record = backups.create_backup(trigger=BackupRecord.Trigger.BEFORE_RESTORE, user=user)
    result = backups.check_backup(record, user=user)
    if not result["ok"] and result.get("part") == "files":
        _undamaged_evidence()  # names how many
    if not result["ok"]:
        raise BackupError(f"The safety backup is not good, so nothing was restored: {result['detail']}")
    return record.stamp


def _nobody_connected() -> None:
    until = time.monotonic() + CLOSING_SECONDS
    while databases.others_connected():
        if time.monotonic() > until:
            raise BackupError("A part of the app is still using the database. Nothing was changed.")
        time.sleep(0.2)


def run(plan_id: str, typed: str, *, user, services: Services) -> dict:
    """Steps 3 to 7. Returns what was done; raises ``BackupError`` with the old copy in use when anything fails."""
    with databases.only_one():
        plan = _fitting(plan_id, typed, user)
        username = user.get_username()
        try:
            services.stop()
            _nobody_connected()
            _still_fits(plan)
            plan.safety_stamp = _safety_backup(user)
            saved = restore_after.saved_backups()
            _still_fits(plan)  # nothing slipped in while the safety backup was made
            _nobody_connected()
            plan.state = SWAPPING
            restore_work.save(plan)
            databases.swap()
        except BaseException:
            if plan.state == SWAPPING:
                _put_back(plan)
            services.start()
            raise
        try:
            vault = restore_vault.add_missing(Path(plan.source))
            restore_after.finish(plan, saved, vault, username=username)
            connection.close()
            services.start()
            plan.state = FINISHED
            restore_work.save(plan)
        except BaseException as exc:
            with suppress(Exception):  # what is still connected to the restored copy is closed by force
                services.stop()
            _put_back(plan)
            services.start()
            if not isinstance(exc, Exception):
                raise
            raise RestoreFailed(f"The restore did not finish, and your data is as it was before. {exc}") from exc
        with suppress(Exception):  # the restore is done; ``recover`` tidies at the next start
            _tidy()
        return {"safety_backup": plan.safety_stamp, "files": vault, "marks_lost": len(plan.comparison["marks_lost"])}


def _put_back(plan: Plan) -> None:
    """The old database under its own name again, whatever happened, and what the restore made removed."""
    if databases.oids().get(databases.names()[0]) != plan.present_oid:
        databases.swap_back()
    restore_work.undone(plan)
    # An update that stopped on the restored copy must not be continued, or "restored", on this one. There was none
    # before the restore: ``prepare`` refuses then.
    upgrade._clear_pending(upgrade.pending_restore_point())
    plan.state = READY
    restore_work.save(plan)
    discard()


def _tidy() -> None:
    restore_work.seen("")  # an earlier "did not finish" is over, and this result is new
    databases.drop(databases.names()[2])
    restore_work.clear()


def recover() -> str:
    """After a crash, before the app starts: "nothing", "put_back" (the old copy is in use) or "tidied" (the restore had
    finished). A plan that only waits for its word is left alone."""
    with databases.only_one():
        try:
            plan = restore_work.load()
        except (ValueError, TypeError):  # an unreadable plan: nothing was swapped unless the old database is aside
            if databases.names()[2] in databases.oids():
                raise
            restore_work.clear()
            return "nothing"
        if plan is None or plan.state == READY:
            return "nothing"
        if plan.state == FINISHED:
            _tidy()
            return "tidied"
        _put_back(plan)
        return "put_back"


def at_start(wait_s: float = 20) -> str:
    """Before every start of the desktop app, while its services are stopped: ``recover``, then drop a comparison nobody
    is looking at any more. Raises, with nothing changed, when an unfinished restore cannot be put right."""
    result = "nothing"
    if restore_work.exists():
        until = time.monotonic() + wait_s
        while True:
            try:
                result = recover()
                break
            except BackupError:  # the command of an app that was killed may still be leaving
                if time.monotonic() > until:
                    raise
                time.sleep(0.5)
    with suppress(Exception), databases.only_one():
        if databases.names()[1] in databases.oids() or restore_work.folder().exists():
            discard()
    return result
