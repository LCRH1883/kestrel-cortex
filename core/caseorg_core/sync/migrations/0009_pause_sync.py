"""Let a person pause this desktop's sync (expand only; SyncPeer stays on this computer)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("sync", "0008_restored_server"),
    ]

    operations = [
        migrations.AddField(
            model_name="syncpeer",
            name="paused_at",
            field=models.DateTimeField(blank=True, null=True, help_text="A person paused sync then (pause.py)"),
        ),
        migrations.AddField(
            model_name="syncpeer",
            name="paused_until",
            field=models.DateTimeField(blank=True, null=True, help_text="The pause ends by itself; empty: until resumed"),
        ),
        migrations.AddField(
            model_name="syncpeer",
            name="paused_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
