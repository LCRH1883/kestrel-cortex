"""Keep verified peer IDs without rewriting original identities or historical changes."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sync", "0005_seed_outbox_for_older_rows")]

    operations = [
        migrations.CreateModel(
            name="SyncIdentityAlias",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("replica_uuid", models.UUIDField()),
                ("remote_uuid", models.UUIDField()),
                ("identity", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="peer_aliases", to="sync.syncidentity",
                )),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("replica_uuid", "remote_uuid"), name="sync_peer_alias"),
            ]},
        ),
    ]
