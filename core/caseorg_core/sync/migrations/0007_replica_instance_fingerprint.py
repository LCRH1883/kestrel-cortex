"""Remember which database this installation's identity was made in, so a copied database is noticed (expand only)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sync", "0006_syncidentityalias")]

    operations = [
        migrations.AddField(
            model_name="replica",
            name="instance_fingerprint",
            field=models.CharField(
                blank=True, default="", db_default="", max_length=64,
                help_text="Hash of the PostgreSQL system identifier and database oid this identity belongs to",
            ),
        ),
    ]
