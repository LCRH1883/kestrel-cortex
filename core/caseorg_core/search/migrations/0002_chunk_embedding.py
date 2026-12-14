import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("search", "0001_fulltext_indexes"),
        ("extraction", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="ChunkEmbedding",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("index_revision", models.CharField(max_length=120)),
                ("source_hash", models.CharField(max_length=64)),
                ("start", models.PositiveIntegerField()),
                ("end", models.PositiveIntegerField()),
                ("vector", models.JSONField()),
                ("block", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="extraction.sourceblock")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("block", "index_revision", "start"), name="search_chunk_unique"),
                    models.CheckConstraint(condition=models.Q(end__gt=models.F("start")), name="search_chunk_nonempty"),
                ],
            },
        ),
    ]
