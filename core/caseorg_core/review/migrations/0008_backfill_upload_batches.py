"""Older files into uploads: link files imported before uploads were recorded to one upload per case, person and day.

Data only: adds ImportBatch rows and links inbox entries (review/upload_backfill.py). Backwards unlinks them and deletes
only the uploads it made ("Grouped by import date"). Safe on the desktop and the server alike: each group's upload has
the same request_id and sync uuid on every copy.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from caseorg_core.review import upload_backfill

    upload_backfill.backfill(apps, using=schema_editor.connection.alias)


def backwards(apps, schema_editor):
    from caseorg_core.review import upload_backfill

    upload_backfill.unlink(apps, using=schema_editor.connection.alias)


class Migration(migrations.Migration):

    dependencies = [
        ("review", "0007_reading_progress_bookmarks"),
        ("documents", "0023_media_transcript_review"),
        ("cases", "0010_case_stages"),
        ("sync", "0007_replica_instance_fingerprint"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
