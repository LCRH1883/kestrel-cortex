from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0013_wacz_kind")]
    operations = [
        migrations.AddField(model_name="sourceanchor", name="archive_url",
                            field=models.TextField(null=True, editable=False)),
        migrations.AddField(model_name="sourceanchor", name="archive_captured_at",
                            field=models.DateTimeField(null=True, editable=False)),
        migrations.AddField(model_name="sourceanchor", name="archive_response_at",
                            field=models.DateTimeField(null=True, editable=False)),
        migrations.AddConstraint(
            model_name="sourceanchor",
            constraint=models.UniqueConstraint(fields=["acquisition", "page"], condition=models.Q(kind="wacz"),
                                               name="osint_wacz_page_anchor"),
        ),
        migrations.AddField(model_name="finding", name="archive_change_key",
                            field=models.CharField(max_length=64, null=True, unique=True, editable=False)),
        migrations.AddField(
            model_name="findingcitation", name="capture_side",
            field=models.CharField(max_length=10, blank=True, default="", db_default="",
                                   choices=[("baseline", "Baseline capture"), ("comparison", "Comparison capture")]),
        ),
    ]
