from django.db import migrations, models


class Migration(migrations.Migration):
    """Add an optional date and time a note is about. Additive: existing notes keep their created date."""

    dependencies = [
        ("drafts", "0005_origin_built"),
    ]

    operations = [
        migrations.AddField(
            model_name="workingdocument",
            name="noted_at",
            field=models.DateTimeField(
                blank=True, null=True,
                help_text="When what the note records took place, if the writer set it; otherwise the note is dated "
                          "created_at",
            ),
        ),
    ]
