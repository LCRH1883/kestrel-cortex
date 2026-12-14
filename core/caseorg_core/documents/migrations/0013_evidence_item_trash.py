import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0012_case_evidence_placed_in"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="evidenceitem", name="trashed_at", field=models.DateTimeField(blank=True, null=True)
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="trashed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="evidenceitem", name="trash_reason", field=models.TextField(blank=True, default="")
        ),
    ]
