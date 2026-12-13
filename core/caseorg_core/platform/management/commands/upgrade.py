"""Upgrade the database to this app version, only when needed, behind a restore point.

    python manage.py upgrade                  upgrade if needed (normal startup path)
    python manage.py upgrade --check          report only; exit 1 if an upgrade is needed
    python manage.py upgrade --json           print the result as JSON
    python manage.py upgrade --allow-row-decrease   a release that intentionally deletes rows
    python manage.py upgrade --no-restore-point     development only (DJANGO_DEBUG=1)

Exit 0 indicates success and 1 indicates a pending upgrade with --check.
Exit 3 means a newer database and 4 means a failure before migration.
Exit 6 means migration or verification failed. Keep the site stopped and preserve
the database, logs and restore point. Only isolated tests opt in to automatic
restore, which returns 2 on successful restore or 5 if restoration failed.
"""

from __future__ import annotations

import json
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import upgrade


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

    def handle(self, *args, **options):
        if options["no_restore_point"] and not settings.DEBUG:
            raise CommandError("--no-restore-point is only allowed with DJANGO_DEBUG=1")
        if options["check"]:
            result = upgrade.check_only()
        else:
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
