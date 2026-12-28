import uuid

from django.db import migrations, models


NAMESPACE = uuid.UUID("5d0f6b0e-6f0c-5c0e-9a53-3f1c1f7c2a11")


def _sync_uuids(connection) -> dict:
    """{case pk: its sync uuid}. Paired copies each run this migration, and must give the same case the same key."""
    if "sync_identity" not in connection.introspection.table_names():
        return {}
    with connection.cursor() as cur:
        cur.execute("SELECT row_pk, uuid FROM sync_identity WHERE table_name = 'cases_proceeding' "
                    "AND deleted_at IS NULL")
        return {row_pk: uid for row_pk, uid in cur.fetchall()}


def _backfill_storage_keys(apps, schema_editor):
    Proceeding = apps.get_model("cases", "Proceeding")
    known = _sync_uuids(schema_editor.connection)
    for proc in Proceeding._base_manager.filter(storage_key__isnull=True).iterator():
        uid = known.get(str(proc.pk))
        proc.storage_key = uuid.uuid5(NAMESPACE, str(uid)) if uid else uuid.uuid4()
        proc.save(update_fields=["storage_key"])


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0010_case_stages"),
    ]

    operations = [
        migrations.AddField(
            model_name="proceeding",
            name="storage_key",
            field=models.UUIDField(
                editable=False,
                help_text="Immutable vault directory key for this case's evidence storage",
                null=True,
            ),
        ),
        migrations.RunPython(_backfill_storage_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="proceeding",
            name="storage_key",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                help_text="Immutable vault directory key for this case's evidence storage",
                unique=True,
            ),
        ),
    ]
