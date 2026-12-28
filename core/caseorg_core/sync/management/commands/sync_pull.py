"""Sync with the paired server once: send this computer's changes and files, then pull the server's.

    python manage.py sync_pull          plain summary
    python manage.py sync_pull --json   the full result as JSON
"""

import json

from django.core.management.base import BaseCommand, CommandError

from caseorg_core.sync.client import sync_once


class Command(BaseCommand):
    help = "Sync with the paired server once (send this computer's changes, then pull the server's)."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true")

    def handle(self, *args, **options):
        result = sync_once()
        if options["json"]:
            self.stdout.write(json.dumps(result, default=str))
        elif result["status"] == "unpaired":
            self.stdout.write("This computer is not paired with a server.")
        elif result["status"] == "paused":
            self.stdout.write(result["detail"])
        else:
            self.stdout.write(
                f"{result['status']}: sent {result.get('pushed', 0)} changes, {result.get('blobs_uploaded', 0)} files; "
                f"received {result.get('applied', 0)} changes, {result.get('blobs', 0)} files"
                + (f"; {len(result['conflicts'])} conflicts for the server to resolve" if result.get("conflicts") else "")
                + (f" — {result['detail']}" if result.get("detail") else "")
            )
        if result["status"] not in ("unpaired", "synced", "paused"):
            raise CommandError(result.get("detail") or result["status"], returncode=1)
