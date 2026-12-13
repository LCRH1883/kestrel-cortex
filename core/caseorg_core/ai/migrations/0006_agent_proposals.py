# Generated manually (expand/contract additive migration)

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0005_agent_privilege_override_append_only_guard"),
        ("cases", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Proposal",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("claim", "Claim / issue"),
                            ("position", "Party position"),
                            ("argument", "Argument"),
                            ("evidence_use", "Evidence use"),
                            ("comment", "Source comment"),
                            ("tag", "Evidence tag"),
                            ("draft", "Working draft"),
                            ("snippet", "AI snippet"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("accepted", "Accepted"),
                            ("rejected", "Rejected"),
                            ("expired", "Expired"),
                        ],
                        default="pending",
                        max_length=20,
                    ),
                ),
                ("title", models.CharField(max_length=300)),
                ("rationale", models.TextField(blank=True)),
                ("payload", models.JSONField(default=dict)),
                ("citations", models.JSONField(blank=True, default=list)),
                ("provider_name", models.CharField(blank=True, max_length=120)),
                ("model_id", models.CharField(blank=True, max_length=200)),
                ("review_notes", models.TextField(blank=True)),
                ("created_object_type", models.CharField(blank=True, max_length=80)),
                ("created_object_id", models.CharField(blank=True, max_length=80)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proceeding",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="ai_proposals",
                        to="cases.proceeding",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "run",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="proposals",
                        to="ai.agentrun",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="proposal",
            index=models.Index(
                fields=["proceeding", "status", "-created_at"],
                name="ai_proposal_proc_stat_crt_idx",
            ),
        ),
    ]
