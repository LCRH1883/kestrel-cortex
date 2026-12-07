"""Sync identities: check or (re)install them.

    python manage.py sync_identity --check       report tables missing triggers / rows missing identities (exit 1)
    python manage.py sync_identity               install missing triggers and backfill new tables
    python manage.py sync_identity --backfill    also backfill every covered table (e.g. after a raw restore)
"""

import json

from django.core.management.base import BaseCommand, CommandError

from caseorg_core.sync.identity import check_identity, install_identity


class Command(BaseCommand):
    help = "Check or install sync identity triggers (sync_identity)."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Report only; exit 1 if anything is missing")
        parser.add_argument("--backfill", action="store_true", help="Backfill identities for every covered table")
        parser.add_argument("--json", action="store_true")

    def handle(self, *args, **options):
        if options["check"]:
            report = check_identity()
            if options["json"]:
                self.stdout.write(json.dumps(report))
            else:
                for t in report["missing_triggers"]:
                    self.stdout.write(f"missing triggers: {t}")
                for t, n in report["missing_rows"].items():
                    self.stdout.write(f"rows without identity: {t} ({n})")
                self.stdout.write("OK" if report["ok"] else "Problems found; run `manage.py sync_identity`.")
            if not report["ok"]:
                raise CommandError("sync identities incomplete", returncode=1)
            return
        report = install_identity(backfill_all=options["backfill"])
        if options["json"]:
            self.stdout.write(json.dumps(report))
        else:
            self.stdout.write(f"triggers added: {len(report['triggers_added'])}")
            for t, n in report["backfilled"].items():
                self.stdout.write(f"backfilled {t}: {n}")
