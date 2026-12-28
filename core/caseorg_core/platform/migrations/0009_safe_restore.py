from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """A new kind of backup (made before a restore) and the note a finished restore leaves. Only adds."""

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0008_date_format_default"),
    ]

    operations = [
        migrations.AlterField(
            model_name="backuprecord",
            name="trigger",
            field=models.CharField(
                choices=[("manual", "Manual"), ("scheduled", "Scheduled"), ("before_erase", "Before erasing a case"),
                         ("before_restore", "Before restoring a backup")],
                default="manual",
                max_length=16,
            ),
        ),
        migrations.CreateModel(
            name="BackupRestore",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField(auto_now_add=True)),
                ("backup_stamp", models.CharField(
                    blank=True, help_text="The restored backup; blank: a file from elsewhere", max_length=32)),
                ("backup_made_at", models.CharField(blank=True, max_length=40)),
                ("safety_stamp", models.CharField(
                    help_text="The backup made just before: restoring it undoes this", max_length=32)),
                ("counts", models.JSONField(default=dict, help_text="What the restore changed, by kind of record")),
                ("marks_lost", models.JSONField(
                    default=list,
                    help_text='[{"kind", "uuid"}]: not-for-court marks and seals that were set after the backup')),
                ("erased_back", models.JSONField(
                    default=list,
                    help_text='[{"model", "uuid"}]: evidence and cases erased for good that came back')),
                ("done_by", models.ForeignKey(
                    blank=True, null=True, on_delete=models.deletion.SET_NULL, related_name="+",
                    to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-at", "-id"]},
        ),
    ]
