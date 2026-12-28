from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("production", "0005_production_delivery")]

    operations = [
        migrations.AddField(
            model_name="productionentry",
            name="bates_pages",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
