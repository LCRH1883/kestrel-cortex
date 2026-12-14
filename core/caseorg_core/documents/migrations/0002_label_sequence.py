from django.db import migrations


class Migration(migrations.Migration):
    """Concurrency-safe source of EV-NNNN labels."""

    dependencies = [("documents", "0001_initial")]

    operations = [
        migrations.RunSQL(
            "CREATE SEQUENCE IF NOT EXISTS evidence_label_seq START 1",
            "DROP SEQUENCE IF EXISTS evidence_label_seq",
        )
    ]
