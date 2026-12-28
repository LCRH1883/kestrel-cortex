import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("osint", "0003_reports"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="SourceAssessment",
            fields=[
                ("acquisition", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True,
                                                     related_name="assessment", serialize=False, to="osint.acquisition")),
                ("rating", models.CharField(choices=[("unassessed", "Unassessed"), ("high", "High"),
                                                     ("medium", "Medium"), ("low", "Low")],
                                            default="unassessed", max_length=10)),
                ("rationale", models.TextField(blank=True, max_length=2000)),
                ("origin", models.CharField(blank=True, max_length=512)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("assessed_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                  related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
