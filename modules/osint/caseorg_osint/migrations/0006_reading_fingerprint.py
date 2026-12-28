from itertools import groupby
from operator import itemgetter

from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import migrations, models

from caseorg_osint.reading_fingerprint import passage_digests_v1, reading_digest_v1


def index_existing_readings(apps, schema_editor):
    alias = schema_editor.connection.alias
    pages = apps.get_model("osint", "SourcePage").objects.using(alias).filter(
        acquisition__text_status__in=("ready", "partial")
    ).order_by("acquisition_id", "number").values_list("acquisition_id", "acquisition__text_status", "text")
    fingerprint = apps.get_model("osint", "ReadingFingerprint")
    pending = []
    for original_id, rows in groupby(pages.iterator(chunk_size=32), key=itemgetter(0)):
        sections = list(rows)
        texts = [text for _, _, text in sections]
        digest = reading_digest_v1(texts) if sections[0][1] == "ready" else ""
        pending.append(fingerprint(acquisition_id=original_id, digest=digest, passages=passage_digests_v1(texts)))
        if len(pending) >= 200:
            fingerprint.objects.using(alias).bulk_create(pending)
            pending.clear()
    if pending:
        fingerprint.objects.using(alias).bulk_create(pending)


class Migration(migrations.Migration):
    dependencies = [("osint", "0005_finding_review_date")]
    operations = [
        migrations.CreateModel(
            name="ReadingFingerprint",
            fields=[
                ("acquisition", models.OneToOneField(primary_key=True, serialize=False, on_delete=models.CASCADE,
                                                     related_name="reading_fingerprint", to="osint.acquisition")),
                ("digest", models.CharField(blank=True, db_index=True, max_length=64)),
                ("passages", ArrayField(models.CharField(max_length=64), default=list, size=None)),
            ],
            options={"indexes": [GinIndex(fields=["passages"], name="osint_passage_digests")]},
        ),
        migrations.RunPython(index_existing_readings, migrations.RunPython.noop),
    ]
