from django.contrib.postgres.fields import ArrayField
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0006_reading_fingerprint")]
    operations = [
        migrations.CreateModel(
            name="PublicDataset",
            fields=[
                ("acquisition", models.OneToOneField(on_delete=models.PROTECT, primary_key=True, serialize=False,
                                                      related_name="public_dataset", to="osint.acquisition")),
                ("edition", models.CharField(max_length=160)),
                ("columns", ArrayField(models.CharField(max_length=240), size=None)),
                ("mapping", models.JSONField()),
                ("row_count", models.PositiveIntegerField()),
            ],
        ),
        migrations.CreateModel(
            name="PublicRecordRow",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.PositiveIntegerField()),
                ("values", ArrayField(models.TextField(), size=None)),
                ("dataset", models.ForeignKey(on_delete=models.PROTECT, related_name="records", to="osint.publicdataset")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("dataset", "number"), name="osint_dataset_row_number"),
            ]},
        ),
        migrations.AddField(model_name="sourceanchor", name="csv_record", field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name="sourceanchor", name="csv_column", field=models.PositiveSmallIntegerField(null=True)),
        migrations.RunSQL(
            """
            CREATE TRIGGER osint_preserve_dataset BEFORE UPDATE OR DELETE ON osint_publicdataset
                FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
            CREATE TRIGGER osint_preserve_dataset_row BEFORE UPDATE OR DELETE ON osint_publicrecordrow
                FOR EACH ROW EXECUTE FUNCTION osint_preserve_source();
            """,
            """
            DROP TRIGGER osint_preserve_dataset_row ON osint_publicrecordrow;
            DROP TRIGGER osint_preserve_dataset ON osint_publicdataset;
            """,
        ),
    ]
