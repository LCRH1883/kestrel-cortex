from django.db import migrations


def seed(apps, schema_editor):
    """Queue rows made on this copy before change capture existed (see identity.seed_outbox).

    Without this, a desktop that already held cases when it was paired never sent those rows, and every row that
    depends on them (parties, documents, links) was refused by the server. Idempotent.
    """
    from caseorg_core.sync.identity import SEED_OUTBOX_SQL

    replica = apps.get_model("sync", "Replica").objects.filter(pk=1).values_list("uuid", flat=True).first()
    if replica is None:
        return
    with schema_editor.connection.cursor() as cur:
        cur.execute(SEED_OUTBOX_SQL, [str(replica), str(replica)])


class Migration(migrations.Migration):
    dependencies = [("sync", "0004_background_sync_schedule")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
