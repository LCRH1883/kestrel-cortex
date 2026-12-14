"""Create a coordinated backup archive (.tar.gz) of the database and vault."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import backups
from caseorg_core.platform.models import BackupRecord


class Command(BaseCommand):
    help = "Create a .tar.gz backup archive containing the PostgreSQL database dump, vault blobs, and manifest."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            dest="output",
            default=None,
            help="Optional directory to write the backup archive into.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Print the backup result as JSON.",
        )

    def handle(self, *args, **options):
        output_dir = Path(options["output"]).expanduser() if options["output"] else None
        try:
            record = backups.create_backup(
                trigger=BackupRecord.Trigger.MANUAL,
                include_vault=True,
                output_dir=output_dir,
            )
        except backups.BackupError as exc:
            raise CommandError(str(exc)) from exc

        archive_path = backups.resolve_archive_path(record)
        payload = {
            **backups.serialize_record(record),
            "path": str(archive_path) if archive_path else None,
        }
        if options["as_json"]:
            self.stdout.write(json.dumps(payload, indent=2))
            return

        self.stdout.write(f"Backup complete: {payload['path'] or record.filename}")
        self.stdout.write(f"  size:   {record.size_bytes} bytes")
        self.stdout.write(f"  sha256: {record.sha256}")
        if record.detail:
            self.stdout.write(f"  note:   {record.detail}")
