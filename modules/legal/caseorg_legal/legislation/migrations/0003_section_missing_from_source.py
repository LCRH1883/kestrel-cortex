"""Record omissions from later imports separately from explicit repeals."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("legislation", "0002_provincial")]

    operations = [
        migrations.AddField(
            model_name="section",
            name="missing_from_source",
            field=models.BooleanField(
                default=False, db_default=False,
                help_text="Kept for a pin or note after the label disappeared from a later import",
            ),
        ),
    ]
