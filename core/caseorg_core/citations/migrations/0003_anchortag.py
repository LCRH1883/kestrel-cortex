import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("cases", "0001_initial"),
        ("citations", "0002_sourcecomment"),
        ("review", "0003_alter_importbatch_source_type"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AnchorTag",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("added_at", models.DateTimeField(auto_now_add=True)),
                ("added_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("anchor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="tags", to="citations.anchor")),
                ("proceeding", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="cases.proceeding")),
                ("tag", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="anchor_tags", to="review.tag")),
            ],
            options={
                "ordering": ["tag__name", "id"],
                "constraints": [models.UniqueConstraint(fields=("anchor", "tag", "proceeding"), name="uniq_anchor_tag")],
            },
        ),
    ]
