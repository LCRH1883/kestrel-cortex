from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("analysis", "0020_report_kinds_things_excerpts")]

    operations = [
        migrations.AddField(
            model_name="linkautomation", name="recovery_cursor",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="linkautomation", name="recovery_since",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
