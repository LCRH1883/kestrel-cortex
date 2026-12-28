from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0023_media_transcript_review")]

    operations = [
        migrations.AddField(
            model_name="documentversion",
            name="requires_parent_access",
            field=models.BooleanField(default=False),
        ),
        migrations.AddIndex(
            model_name="documentversion",
            index=models.Index(fields=["evidence_item", "blob"], condition=models.Q(requires_parent_access=True),
                               name="doc_version_source_access_idx"),
        ),
    ]
