"""Upgrade the database to this app version, only when needed, behind a restore point.

    python manage.py upgrade                  upgrade if needed (normal startup path)
    python manage.py upgrade --check          report only; exit 1 if an upgrade is needed
    python manage.py upgrade --json           print the result as JSON
    python manage.py upgrade --allow-row-decrease   a release that intentionally deletes rows
    python manage.py upgrade --no-restore-point     development only (DJANGO_DEBUG=1)
    python manage.py upgrade --restore-pending      put the database back to the restore point of an
                                                    upgrade that was interrupted or failed (exit 2)

Exit 0 indicates success and 1 indicates a pending upgrade with --check.
Exit 3 means a newer database and 4 means a failure before migration.
Exit 6 means migration or verification failed. Keep the site stopped and preserve
the database, logs and restore point. Only isolated tests opt in to automatic
restore, which returns 2 on successful restore or 5 if restoration failed.
Desktop app: before anything else, a restore of a backup that did not finish is put right. Exit 7 means that could not be
done; nothing was changed, and the app must not start.
"""

from __future__ import annotations

import json
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import upgrade, version

RESTORE_UNFINISHED = 7

class Command(BaseCommand):
    help = "Upgrade the database to this app version if needed, behind an automatic restore point."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Report only; exit 1 if an upgrade is needed")
        parser.add_argument("--json", action="store_true", help="Print the result as JSON")
        parser.add_argument(
            "--allow-row-decrease",
            action="store_true",
            help="Warn instead of failing when a table has fewer rows afterwards (intentional deletions)",
        )
        parser.add_argument(
            "--no-restore-point", action="store_true", help="Skip the restore point (development only)"
        )
        parser.add_argument(
            "--restore-pending",
            action="store_true",
            help="Restore the database from the restore point of an unfinished upgrade",
        )

    def handle(self, *args, **options):
        if options["no_restore_point"] and not settings.DEBUG:
            raise CommandError("--no-restore-point is only allowed with DJANGO_DEBUG=1")
        if options["check"]:
            result = upgrade.check_only()
        elif options["restore_pending"]:
            result = upgrade.restore_pending()
        else:
            if version.EDITION == "desktop":
                self._finish_restore()
            result = upgrade.run_upgrade(
                restore_point=not options["no_restore_point"],
                allow_row_decrease=options["allow_row_decrease"],
            )
        if options["json"]:
            self.stdout.write(json.dumps(result.as_dict(), indent=2))
        else:
            for s in result.steps:
                mark = "ok  " if s["ok"] else "FAIL"
                self.stdout.write(f"  [{mark}] {s['step']} ({s['seconds']}s) {s['detail']}".rstrip())
            (self.stdout.write if result.code in (upgrade.OK, upgrade.NEEDS_UPGRADE) else self.stderr.write)(
                result.message
            )
        if result.code:
            sys.exit(result.code)

    def _finish_restore(self) -> None:
        from caseorg_core.platform import restore_plan

        try:
            done = restore_plan.at_start()
        except Exception as exc:  # noqa: BLE001 - whatever it was, the app must not start on the wrong copy
            self.stderr.write(f"A restore of a backup did not finish and could not be put right: {exc}")
            sys.exit(RESTORE_UNFINISHED)
        if done != "nothing":
            self.stdout.write(f"  [ok  ] unfinished restore of a backup: {done}")
