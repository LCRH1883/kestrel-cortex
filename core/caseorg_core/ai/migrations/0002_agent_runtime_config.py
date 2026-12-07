from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AgentRuntimeConfig",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "allow_scratch_file_tools",
                    models.BooleanField(
                        default=False,
                        help_text="Allow opt-in built-in Read/Edit/Write tools confined to a run's scratch folder",
                    ),
                ),
                (
                    "allow_web_search",
                    models.BooleanField(
                        default=False,
                        help_text="Allow opt-in built-in WebSearch tool for agent CLI runs",
                    ),
                ),
                (
                    "persist_cli_sessions",
                    models.BooleanField(
                        default=False,
                        help_text="Keep CLI session files on disk for resume instead of running ephemereally",
                    ),
                ),
                ("auto_cleanup_enabled", models.BooleanField(default=True)),
                ("retention_days", models.PositiveSmallIntegerField(default=7)),
                ("max_storage_mb", models.PositiveIntegerField(default=500)),
                ("keep_previous_versions", models.PositiveSmallIntegerField(default=1)),
                ("last_cleanup_at", models.DateTimeField(blank=True, null=True)),
                ("last_cleanup_freed_bytes", models.BigIntegerField(default=0)),
                ("last_cleanup_summary", models.TextField(blank=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "AI agent runtime configuration",
            },
        ),
    ]
