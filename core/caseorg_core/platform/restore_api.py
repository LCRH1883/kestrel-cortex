"""Settings → Backups → "Restore…" (desktop app, owner). The window compares, shows what would change and asks for the
word; ``confirm`` gives it a key for the desktop program, which carries the restore out (``restore_shell``)."""

from __future__ import annotations

import os
import threading

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from . import access, damaged_evidence, restore_databases as databases, restore_marks, restore_plan, restore_work, version
from .backups import BackupError, resolve_archive_path
from .models import BackupRecord, BackupRestore


class Comparison:
    """The one comparison that may run. The desktop app has one server process, so this can live in its memory."""

    def __init__(self):
        self.lock = threading.Lock()
        self.backup: int | None = None
        self.step, self.cancelled = "", False

    def begin(self, backup: int) -> None:
        with self.lock:
            if self.backup is not None:
                raise BackupError("Another comparison is still running. Wait a moment and try again.")
            self.backup, self.step, self.cancelled = backup, "", False

    def reached(self, step: str) -> None:
        self.step = step
        if self.cancelled:
            raise restore_plan.Cancelled("The comparison was cancelled. Nothing was changed.")

    def end(self) -> None:
        self.backup = None


COMPARING = Comparison()


def _offered(user) -> bool:
    """May this person restore here? Never on the office server, nor on a copy that other computers sync with."""
    if not settings.CASEORG_RESTORE_WINDOW or version.EDITION != "desktop" or os.environ.get("POSTGRES_APP_USER"):
        return False
    try:
        restore_plan.refuse_here(user)
        restore_plan.refuse_syncing(databases.names()[0])
    except BackupError:
        return False
    return True


def _owner(request: Request) -> None:
    if not _offered(request.user):
        raise PermissionDenied("A backup cannot be restored from here.")


def _refused(exc: BackupError) -> Response:
    code = {restore_plan.PlanExpired: "expired", restore_plan.Cancelled: "cancelled",
            restore_plan.DamagedEvidence: "damaged_evidence"}.get(type(exc), "refused")
    return Response({"detail": str(exc), "code": code}, status=409)


def _plan(user) -> dict | None:
    try:
        plan = restore_work.load()
    except (ValueError, TypeError):
        return None
    if plan is None or plan.state != restore_work.READY:
        return None
    found = plan.comparison
    record = BackupRecord.objects.filter(stamp=plan.stamp).first() if plan.stamp else None
    named = [{"model": e["model"], "name": e["name"]} for e in found["erased"]["named"] if e["name"]]
    return {
        "id": plan.id, "backup_id": record.pk if record else None, "made_at": plan.made_at, "version": plan.version,
        "kinds": found["kinds"], "shared": found["shared"], "marks": restore_marks.listing(found["marks_lost"], user, restored=False),
        "erased": {"cases": found["erased"]["cases"], "items": found["erased"]["items"], "named": named},
        "unsent": found["unsent"], "sign_in_differs": found["sign_in_differs"],
        "files_away": found["files_away"], "files_missing": found["files_missing"],
    }


def _last(user) -> dict | None:
    done = BackupRestore.objects.first()
    if done is None:
        return None
    safety = BackupRecord.objects.filter(stamp=done.safety_stamp).first()
    return {
        "at": done.at, "backup_made_at": done.backup_made_at, "safety_name": safety.filename if safety else done.safety_stamp,
        "undo_id": safety.pk if safety and resolve_archive_path(safety) else None,
        "files_added": done.counts.get("files", {}).get("added", 0), "files_away": done.counts.get("files", {}).get("away", 0),
        "pair_again": bool(done.counts.get("was_paired")) and not _paired(), "marks_lost": len(done.marks_lost),
        "seen": restore_work.note().get("seen") == done.safety_stamp,
    }


def _paired() -> bool:
    from caseorg_core.sync.models import SyncPeer

    return SyncPeer.objects.exclude(device_token="").exists()


def _forget() -> None:
    with databases.only_one():
        restore_plan.discard()


@api_view(["GET"])
def status_view(request: Request) -> Response:
    """What the Backups page needs: may this person restore, is a comparison running or waiting, how the last one went."""
    owner = version.EDITION == "desktop" and access.can(request.user, access.RESTORE_BACKUP)
    offered = _offered(request.user)
    return Response({
        "offered": offered,
        "comparing": {"backup_id": COMPARING.backup, "step": COMPARING.step} if offered and COMPARING.backup else None,
        "undone_at": restore_work.note().get("undone_at") if owner else None,
        "last": _last(request.user) if owner else None,
    })


@api_view(["GET"])
def marks_view(request: Request) -> Response:
    """The marks the last restore lost: named where this person may see the file, otherwise counted."""
    if not access.can(request.user, access.RESTORE_BACKUP):
        raise PermissionDenied("Only the owner can see this list.")
    done = BackupRestore.objects.first()
    return Response(restore_marks.listing(done.marks_lost if done else [], request.user, restored=True))


@api_view(["POST"])
def compare_view(request: Request, backup_id: int) -> Response:
    """Check the backup and compare it with the present data. Takes minutes; answers when it is done."""
    _owner(request)
    record = get_object_or_404(BackupRecord, pk=backup_id)
    try:
        COMPARING.begin(record.pk)
        try:
            restore_plan.prepare(record, user=request.user, step=COMPARING.reached)
            if COMPARING.cancelled:  # after the last step
                _forget()
                COMPARING.reached("cancelled")
        finally:
            COMPARING.end()
    except BackupError as exc:
        return _refused(exc)
    return Response(_plan(request.user))


@api_view(["POST"])
def cancel_view(request: Request) -> Response:
    """Stop a running comparison at its next step, and forget one that is ready."""
    _owner(request)
    if COMPARING.backup is not None:
        COMPARING.cancelled = True
    else:
        try:
            _forget()
        except BackupError as exc:
            return _refused(exc)
    return Response({"ok": True})


@api_view(["POST"])
def confirm_view(request: Request) -> Response:
    _owner(request)
    try:
        key = restore_plan.confirm(str(request.data.get("plan", "")), str(request.data.get("word", "")), user=request.user)
    except BackupError as exc:
        return _refused(exc)
    return Response({"key": key})


@api_view(["POST"])
def seen_view(request: Request) -> Response:
    """The owner read how the last restore went."""
    if not access.can(request.user, access.RESTORE_BACKUP):
        raise PermissionDenied("Only the owner can do this.")
    done = BackupRestore.objects.first()
    restore_work.seen(done.safety_stamp if done else "")
    return Response({"ok": True})


@api_view(["GET"])
def damaged_view(request: Request) -> Response:
    """Settings → Diagnostics: evidence files that did not match their fingerprints when a restore was prepared."""
    if not request.user.is_staff:
        raise PermissionDenied("Only staff can see diagnostics.")
    return Response(damaged_evidence.listing(request.user))
