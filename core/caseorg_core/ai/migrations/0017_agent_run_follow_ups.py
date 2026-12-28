import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0016_task_event_proposals"),
    ]

    operations = [
        migrations.AddField(
            model_name="agentrun",
            name="continues",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name="follow_ups", to="ai.agentrun",
            ),
        ),
        migrations.AddField(
            model_name="agentrun",
            name="reads_tracked",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.CreateModel(
            name="AgentRunRead",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tool", models.CharField(max_length=80)),
                ("version_ids", models.JSONField(default=list)),
                ("block_ids", models.JSONField(default=list)),
                ("anchor_ids", models.JSONField(default=list)),
                ("snippet_ids", models.JSONField(default=list)),
                ("broad", models.BooleanField(default=False)),
                ("chat_states", models.JSONField(default=dict)),
                ("complete", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("run", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="reads", to="ai.agentrun",
                )),
            ],
            options={"ordering": ["id"]},
        ),
    ]
