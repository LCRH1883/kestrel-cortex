"""Remember how far this copy has seen its server, so a server restored from an older backup is noticed (expand only)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sync", "0007_replica_instance_fingerprint")]

    operations = [
        migrations.AddField(
            model_name="syncpeer",
            name="hub_position",
            field=models.BigIntegerField(
                default=0, db_default=0,
                help_text="Highest hub SyncChange.seq this copy has seen; last_cursor can start again",
            ),
        ),
        migrations.AddField(
            model_name="syncpeer",
            name="hub_restore_id",
            field=models.CharField(
                blank=True, max_length=64, null=True,
                help_text="The newest restore of the hub this copy knows of; empty: none, null: never told",
            ),
        ),
        migrations.AddField(
            model_name="syncpeer",
            name="rejoin_base",
            field=models.BigIntegerField(
                blank=True, null=True,
                help_text="Set while catching up with a restored hub: up to here both histories agree",
            ),
        ),
        migrations.AlterField(
            model_name="syncpeer",
            name="status",
            field=models.CharField(
                choices=[
                    ("idle", "Not synced yet"),
                    ("syncing", "Syncing"),
                    ("synced", "Up to date"),
                    ("offline", "Server not reachable"),
                    ("paused_update_desktop", "Paused: update this desktop app"),
                    ("paused_update_server", "Paused: the server needs updating"),
                    ("paused_protocol", "Paused: sync versions differ"),
                    ("error", "Error"),
                    ("revoked", "Access removed by the server"),
                    ("server_restored", "Stopped: the server was restored from a backup"),
                ],
                default="idle", max_length=32,
            ),
        ),
    ]
