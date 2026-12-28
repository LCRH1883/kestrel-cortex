"""manage.py backfill_upload_batches: group files that still have no upload by case, person and import day.

The review 0008 migration does this once at upgrade. Run this when files arrived later without an upload, for example
synced from a copy that had not been upgraded yet. Safe to run any time and on any copy: it only links files that
have no upload and reuses each day's grouped upload (review/upload_backfill.py).
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from caseorg_core.review import upload_backfill


class Command(BaseCommand):
    help = "Group files with no upload into uploads by case, person and import day. Safe to run again."

    def handle(self, *args, **options):
        with transaction.atomic():
            linked = upload_backfill.backfill()
        self.stdout.write(f"Linked {linked} file{'' if linked == 1 else 's'} to uploads grouped by import date.")
