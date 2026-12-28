"""Add scope_labels to AiQuestion: the evidence items a question is about (empty = the whole case). Additive."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0008_ai_fast_mode"),
    ]

    operations = [
        migrations.AddField(
            model_name="aiquestion",
            name="scope_labels",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
