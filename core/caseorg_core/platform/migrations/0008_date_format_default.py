from django.db import migrations, models


class Migration(migrations.Migration):
    """New installations show dates as "7 Dec 2026". A format someone chose stays as chosen."""

    dependencies = [("core", "0007_account_protection")]

    operations = [
        migrations.AlterField(
            model_name="displaysettings",
            name="date_format",
            field=models.CharField(
                choices=[("YYYY-MM-DD", "YYYY-MM-DD"), ("DD/MM/YYYY", "DD/MM/YYYY"), ("MM/DD/YYYY", "MM/DD/YYYY"),
                         ("D MMM YYYY", "D MMM YYYY")],
                default="D MMM YYYY",
                max_length=12,
            ),
        ),
    ]
