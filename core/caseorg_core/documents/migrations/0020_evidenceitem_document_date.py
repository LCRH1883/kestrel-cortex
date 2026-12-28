"""Expand only: the date a document bears, entered by the user (nullable, no backfill)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0019_evidenceflag"),
    ]

    operations = [
        migrations.AddField(
            model_name="evidenceitem",
            name="document_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
