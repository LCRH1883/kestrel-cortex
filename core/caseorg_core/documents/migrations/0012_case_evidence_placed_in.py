from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0011_use_grant_change_append_only_guard")]

    operations = [
        migrations.AddField(
            model_name="caseevidence",
            name="placed_in",
            field=models.CharField(blank=True, default="", max_length=30),
        ),
    ]
