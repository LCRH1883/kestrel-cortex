from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0007_public_records")]
    operations = [
        migrations.AddField(
            model_name="acquisition", name="kind",
            field=models.CharField(max_length=12, choices=[("file", "Original file"), ("browser", "Browser capture"),
                                                           ("dataset", "Public-record dataset")],
                                   default="file", db_default="file"),
        ),
    ]
