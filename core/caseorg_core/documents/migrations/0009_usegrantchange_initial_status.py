"""Allow blank from_status (initial grant creation) and blank reason on UseGrantChange."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0008_use_grant_changes"),
    ]

    operations = [
        migrations.AlterField(
            model_name="usegrantchange",
            name="from_status",
            field=models.CharField(
                blank=True,
                choices=[("pending", "Pending review"), ("approved", "Approved"), ("revoked", "Revoked")],
                default="",
                max_length=10,
            ),
        ),
        migrations.AlterField(
            model_name="usegrantchange",
            name="reason",
            field=models.TextField(blank=True),
        ),
    ]
