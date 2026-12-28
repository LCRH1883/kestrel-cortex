"""Carry out a restore the owner confirmed in Settings → Backups. Started by the desktop app, which keeps the database
running and stops and starts the rest when this asks (``platform.restore_shell``). Not for use by hand: without the
key from the window it does nothing."""

from __future__ import annotations

import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from caseorg_core.platform import restore_plan, restore_shell
from caseorg_core.platform.backups import BackupError


class Command(BaseCommand):
    help = "Used by the desktop app: carry out a restore confirmed in Settings → Backups."
    requires_system_checks = []
    stealth_options = ("source", "out")  # tests

    def handle(self, *args, **options):
        shell = restore_shell.Shell(options.get("source") or sys.stdin, options.get("out") or self.stdout._out)
        try:
            if not settings.CASEORG_RESTORE_WINDOW:
                raise BackupError("Restoring from this window is not turned on. Nothing was changed.")
            asked = restore_shell.read(shell.source)
            done = restore_plan.run_confirmed(str(asked.get("plan")), str(asked.get("word")), str(asked.get("key")),
                                              services=shell)
        except Exception as exc:  # noqa: BLE001 - the window always gets an answer
            known = isinstance(exc, BackupError)
            shell.say(restore="failed", running=shell.running, message=str(exc) if known else
                      "The restore did not finish, and your data is as it was before.")
            if not known:
                raise
            return
        shell.say(restore="done", safety_backup=done["safety_backup"])
