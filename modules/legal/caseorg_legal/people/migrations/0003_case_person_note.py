import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Adds one table; nothing existing changes."""

    dependencies = [
        ("people", "0002_witnesses_from_parties"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CasePersonNote",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("why", models.TextField(blank=True, db_default="", default="", max_length=2000)),
                ("added_at", models.DateTimeField(blank=True, help_text="When it was added to the kept record's text",
                                                  null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("party", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="case_notes",
                                            to="cases.party")),
                ("proceeding", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                                 related_name="person_notes", to="cases.proceeding")),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                 related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "note on why they matter",
                "verbose_name_plural": "notes on why they matter",
                "constraints": [models.UniqueConstraint(fields=("proceeding", "party"), name="uniq_case_person_note")],
            },
        ),
    ]
