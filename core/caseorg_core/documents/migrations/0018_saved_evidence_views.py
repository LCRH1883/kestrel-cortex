"""Saved evidence views move from each browser's storage into the database, so they sync (expand only)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("cases", "0007_proceeding_trash"),
        ("documents", "0017_evidence_link_relationship"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SavedEvidenceView",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80)),
                ("definition", models.JSONField(default=dict, help_text="side, q, kind, flag, processing, linked, related")),
                ("client_key", models.CharField(
                    help_text="Same key, owner and case = the same view on every copy (import or retry)", max_length=64)),
                ("revision", models.PositiveIntegerField(default=1, help_text="Optimistic concurrency for edits on this copy")),
                ("deleted_at", models.DateTimeField(blank=True, help_text="Deleted views stay deleted in sync", null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="evidence_views",
                                            to=settings.AUTH_USER_MODEL)),
                ("proceeding", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="evidence_views",
                                                 to="cases.proceeding")),
            ],
            options={
                "ordering": ["proceeding", "name", "id"],
                "indexes": [models.Index(fields=["owner", "proceeding", "client_key"], name="documents_view_key_idx")],
            },
        ),
    ]
