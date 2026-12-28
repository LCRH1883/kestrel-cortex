from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0004_source_assessment")]
    operations = [
        migrations.AddField(
            model_name="finding", name="review_date", field=models.DateField(blank=True, null=True),
        ),
    ]
