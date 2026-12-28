import django.contrib.postgres.fields
import django.contrib.postgres.indexes
import django.db.models.deletion
from django.db import migrations, models


def schedule(apps, schema_editor):
    apps.get_model("django_q", "Schedule").objects.update_or_create(
        name="check-common-origins",
        defaults={"func": "caseorg_legal.analysis.services.origin_scan.tick",
                  "schedule_type": "I", "minutes": 10, "repeats": -1},
    )


def unschedule(apps, schema_editor):
    apps.get_model("django_q", "Schedule").objects.filter(name="check-common-origins").delete()


def link(to, help_text=""):
    return models.ForeignKey(help_text=help_text, on_delete=django.db.models.deletion.CASCADE, related_name="+", to=to)


def hashes(help_text):
    return django.contrib.postgres.fields.ArrayField(
        base_field=models.BigIntegerField(), default=list, help_text=help_text, size=None)


class Migration(migrations.Migration):

    dependencies = [
        ("analysis", "0023_court_links"),
        ("cases", "0011_proceeding_storage_key"),
        ("django_q", "0019_alter_task_options_alter_ormq_key_alter_ormq_lock_and_more"),
        ("documents", "0025_case_owned_evidence_and_vaults"),
        ("extraction", "0006_pdf_reading_preview"),
    ]

    operations = [
        migrations.CreateModel(
            name="OriginPrint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rule", models.PositiveSmallIntegerField()),
                ("own", hashes("Runs in the item's own text")),
                ("quoted", hashes("Runs in earlier messages it quotes")),
                ("ocr", models.BooleanField(default=False)),
                ("run", link("extraction.extractionrun")),
                ("version", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="+",
                                                 to="documents.documentversion")),
            ],
            options={"indexes": [
                django.contrib.postgres.indexes.GinIndex(fields=["own"], name="origin_print_own"),
                django.contrib.postgres.indexes.GinIndex(fields=["quoted"], name="origin_print_quoted"),
            ]},
        ),
        migrations.CreateModel(
            name="OriginCheck",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rule", models.PositiveSmallIntegerField()),
                ("failed", models.BooleanField(default=False)),
                ("checked_at", models.DateTimeField(auto_now=True)),
                ("proceeding", link("cases.proceeding")),
                ("run", link("extraction.extractionrun")),
                ("version", link("documents.documentversion")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("proceeding", "version"), name="uniq_origin_check"),
            ]},
        ),
        migrations.CreateModel(
            name="OriginMatch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("quoted", "Quotes an earlier email"),
                                                   ("similar", "Shares most of its text")], max_length=8)),
                ("share", models.FloatField(
                    help_text="Part of the quoted text, or of the first item, found in the other")),
                ("other_share", models.FloatField()),
                ("own_words", models.PositiveIntegerField(
                    default=0, help_text="Words the first item has besides the shared text")),
                ("passages", models.JSONField(
                    default=list, help_text="[{a: [[block, start, end]], b: [...]}]; never text")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("other", link("documents.documentversion", "The quoted email, or the second similar item")),
                ("other_run", link("extraction.extractionrun")),
                ("proceeding", link("cases.proceeding")),
                ("run", link("extraction.extractionrun")),
                ("version", link("documents.documentversion", "The quoting message, or the first of two similar items")),
            ],
            options={"ordering": ["id"], "constraints": [
                models.UniqueConstraint(fields=("proceeding", "version", "other"), name="uniq_origin_match"),
                models.CheckConstraint(condition=models.Q(("version", models.F("other")), _negated=True),
                                       name="origin_match_two_versions"),
            ]},
        ),
        migrations.RunPython(schedule, unschedule),
    ]
