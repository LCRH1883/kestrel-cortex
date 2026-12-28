"""Two more ways a sync conflict can end: merged detail by detail, or both versions kept."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sync", "0009_pause_sync")]

    operations = [
        migrations.AlterField(
            model_name="syncconflict",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Waiting for a decision"),
                    ("keep_server", "Kept the server version"),
                    ("apply_desktop", "Used the desktop version"),
                    ("merge", "Merged both versions"),
                    ("keep_both", "Kept both versions"),
                ],
                default="pending", max_length=16,
            ),
        ),
    ]
