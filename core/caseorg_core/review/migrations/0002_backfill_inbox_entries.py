"""Give every acquisition that predates the inbox an InboxEntry.

Copies with an approved grant were assigned by the user at import: "classified".
Anything else waits for review: "unreviewed".
"""

from django.db import migrations


def backfill(apps, schema_editor):
    Acquisition = apps.get_model("documents", "Acquisition")
    UseGrant = apps.get_model("documents", "UseGrant")
    InboxEntry = apps.get_model("review", "InboxEntry")
    granted = set(UseGrant.objects.filter(status="approved").values_list("acquisition_id", flat=True))
    existing = set(InboxEntry.objects.values_list("acquisition_id", flat=True))
    InboxEntry.objects.bulk_create(
        InboxEntry(acquisition_id=a.id, intake_status="classified" if a.id in granted else "unreviewed")
        for a in Acquisition.objects.exclude(id__in=existing)
    )


class Migration(migrations.Migration):
    dependencies = [("review", "0001_initial")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
