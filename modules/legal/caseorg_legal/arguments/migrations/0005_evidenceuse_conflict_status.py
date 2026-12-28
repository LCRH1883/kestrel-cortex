"""Retain a superseded offline review without exposing it as effective evidence."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("arguments", "0004_record_links")]

    operations = [
        migrations.AlterField(
            model_name="evidenceuse",
            name="review_status",
            field=models.CharField(
                choices=[("draft", "Draft"), ("reviewed", "Reviewed"), ("conflict", "Superseded offline review")],
                default="draft", max_length=10,
            ),
        ),
    ]
