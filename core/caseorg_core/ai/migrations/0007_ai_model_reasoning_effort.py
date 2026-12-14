"""Add reasoning_effort to AiProfile, AgentRun, and AiQuestion, plus AiQuestion.model_id."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0006_agent_proposals"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiprofile",
            name="reasoning_effort",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="aiquestion",
            name="model_id",
            field=models.CharField(blank=True, default="", max_length=200),
        ),
        migrations.AddField(
            model_name="aiquestion",
            name="reasoning_effort",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
        migrations.AddField(
            model_name="agentrun",
            name="reasoning_effort",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
    ]
