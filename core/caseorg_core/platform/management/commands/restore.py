"""Verify and restore a backup archive (.tar.gz) or backup directory."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import backups


class Command(BaseCommand):
    help = "Verify a backup (.tar.gz or directory) and optionally restore the database and vault."

    def add_arguments(self, parser):
        parser.add_argument(
            "source",
            help="Path to a .tar.gz backup archive or a directory created by scripts/backup.sh.",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Actually perform the restore (without --yes, only verifies the backup and prints a summary).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Replace an existing non-empty database and vault.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Print the result as JSON.",
        )

    def handle(self, *args, **options):
        source = Path(options["source"]).expanduser()
        try:
            result = backups.restore_backup(
                source,
                yes=bool(options["yes"]),
                force=bool(options["force"]),
            )
        except backups.BackupError as exc:
            raise CommandError(str(exc)) from exc

        if options["as_json"]:
            self.stdout.write(json.dumps(result, indent=2))
            return

        if not result["restored"]:
            self.stdout.write(f"Backup verified ({result['source_kind']}): {result['source']}")
            self.stdout.write(f"  created_at:  {result.get('created_at') or 'unknown'}")
            self.stdout.write(f"  vault_files: {result['vault_files']}")
            self.stdout.write(
                f"  target:      {result['target_tables']} table(s), {result['target_vault_files']} vault file(s)"
            )
            self.stdout.write("Dry run only — nothing was changed. Re-run with --yes to restore.")
            return

        self.stdout.write(f"Restore complete: {result['source']}")
        self.stdout.write(f"  vault_files restored: {result.get('extracted_vault_files', 0)}")
