from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0012_place_observations")]
    operations = [
        migrations.AlterField(
            model_name="acquisition", name="kind",
            field=models.CharField(
                max_length=12, default="file", db_default="file",
                choices=[("file", "Original file"), ("browser", "Browser capture"),
                         ("dataset", "Public-record dataset"), ("wacz", "WACZ web archive")],
            ),
        ),
    ]
