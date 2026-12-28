"""Add case-scoped importance flags on evidence items and passages."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("cases", "0008_name_rejection"),
        ("citations", "0004_anchor_carry"),
        ("documents", "0018_saved_evidence_views"),
    ]

    operations = [
        migrations.CreateModel(
            name="EvidenceFlag",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("importance", models.CharField(
                    blank=True, null=True, max_length=10,
                    choices=[
                        ("critical", "Critical"), ("important", "Important"),
                        ("potential", "Potential"), ("background", "Background"),
                    ],
                )),
                ("note", models.TextField(blank=True)),
                ("anchor", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name="+", to="citations.anchor",
                )),
                ("evidence_item", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="+", to="documents.evidenceitem",
                )),
                ("proceeding", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="+", to="cases.proceeding",
                )),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("proceeding", "evidence_item"),
                        condition=models.Q(anchor__isnull=True),
                        name="evidence_flag_file_unique",
                    ),
                    models.UniqueConstraint(
                        fields=("proceeding", "evidence_item", "anchor"),
                        condition=models.Q(anchor__isnull=False),
                        name="evidence_flag_passage_unique",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(importance__isnull=True, note="")
                        | models.Q(
                            importance__isnull=False,
                            importance__in=["critical", "important", "potential", "background"],
                        ),
                        name="evidence_flag_valid_importance",
                    ),
                ],
            },
        ),
    ]
