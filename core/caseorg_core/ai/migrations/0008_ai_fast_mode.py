"""Add fast_mode boolean to AgentRun and AiQuestion."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0007_ai_model_reasoning_effort"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiquestion",
            name="fast_mode",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="agentrun",
            name="fast_mode",
            field=models.BooleanField(default=False),
        ),
    ]
