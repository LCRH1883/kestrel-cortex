"""The app version each side of a pairing last said it runs, for the "update available" lines (expand only)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sync", "0010_conflict_merge_statuses")]

    operations = [
        migrations.AddField(
            model_name="syncdevice",
            name="app_version",
            field=models.CharField(
                blank=True, db_default="", default="",
                help_text="x.y.z the desktop last said it runs; empty: not known", max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="syncpeer",
            name="hub_version",
            field=models.CharField(
                blank=True, db_default="", default="",
                help_text="x.y.z the server last said it runs; empty: not known", max_length=20,
            ),
        ),
    ]
