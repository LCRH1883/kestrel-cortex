import django.db.models.deletion
from django.db import migrations, models


def _shared_ids(connection) -> dict:
    """{case pk: its sync uuid}: the one case id that paired copies have in common."""
    if "sync_identity" not in connection.introspection.table_names():
        return {}
    with connection.cursor() as cur:
        cur.execute("SELECT row_pk, uuid FROM sync_identity WHERE table_name = 'cases_proceeding'")
        return {row_pk: str(uid) for row_pk, uid in cur.fetchall()}


def _first_case(rows, shared: dict) -> int | None:
    """The case to own an item, from [(when, case pk)]. Paired copies each run this and must pick the same one, so a
    tie is settled by the shared id, never by a local row number."""
    return min(rows, key=lambda r: (r[0], shared.get(str(r[1]), ""), r[1]))[1] if rows else None


def _backfill_single_case_ownership(apps, schema_editor):
    EvidenceItem = apps.get_model("documents", "EvidenceItem")
    CaseEvidence = apps.get_model("documents", "CaseEvidence")
    UseGrant = apps.get_model("documents", "UseGrant")
    LabelAlias = apps.get_model("documents", "LabelAlias")

    # Assign each existing item to its earliest owning proceeding (multi-case splits are
    # handled safely with file copies by `manage.py migrate_case_vaults`).
    shared = _shared_ids(schema_editor.connection)
    for item in EvidenceItem.objects.filter(proceeding__isnull=True).iterator():
        proc_id = _first_case(
            list(CaseEvidence.objects.filter(evidence_item_id=item.pk).values_list("added_at", "proceeding_id")), shared
        )
        if proc_id is None:
            proc_id = _first_case(
                list(UseGrant.objects.filter(acquisition__evidence_item_id=item.pk, status="approved")
                     .values_list("acquisition__created_at", "proceeding_id")), shared
            )
        if proc_id is not None:
            EvidenceItem.objects.filter(pk=item.pk).update(proceeding_id=proc_id)
            LabelAlias.objects.filter(evidence_item_id=item.pk, proceeding__isnull=True).update(
                proceeding_id=proc_id
            )


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0011_proceeding_storage_key"),
        ("documents", "0024_documentversion_requires_parent_access"),
    ]

    operations = [
        migrations.AddField(
            model_name="blob",
            name="proceeding",
            field=models.ForeignKey(
                blank=True,
                help_text="Case whose vault stores these bytes; empty = Evidence Inbox staging",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="blobs",
                to="cases.proceeding",
            ),
        ),
        migrations.AlterField(
            model_name="blob",
            name="sha256",
            field=models.CharField(db_index=True, max_length=64),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="proceeding",
            field=models.ForeignKey(
                blank=True,
                help_text="Case owning this item; empty = unassigned in the Evidence Inbox",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="evidence_items",
                to="cases.proceeding",
            ),
        ),
        migrations.AlterField(
            model_name="evidenceitem",
            name="label",
            field=models.CharField(db_index=True, help_text="Per-case working label, e.g. EV-0042", max_length=30),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_proceeding",
            field=models.ForeignKey(
                blank=True,
                help_text="Case this copy was sent from, if any",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="outbound_evidence_copies",
                to="cases.proceeding",
            ),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_case_code",
            field=models.CharField(blank=True, db_default="", default="", max_length=20),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_case_label",
            field=models.CharField(blank=True, db_default="", default="", max_length=200),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_item_label",
            field=models.CharField(blank=True, db_default="", default="", max_length=30),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_version",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="evidenceitem",
            name="origin_sha256",
            field=models.CharField(blank=True, db_default="", default="", max_length=64),
        ),
        migrations.AddField(
            model_name="labelalias",
            name="proceeding",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="cases.proceeding",
            ),
        ),
        migrations.AlterField(
            model_name="labelalias",
            name="label",
            field=models.CharField(db_index=True, max_length=30),
        ),
        migrations.RunPython(_backfill_single_case_ownership, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="blob",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", False)),
                fields=("proceeding", "sha256"),
                name="uniq_case_blob_sha256",
            ),
        ),
        migrations.AddConstraint(
            model_name="blob",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", True)),
                fields=("sha256",),
                name="uniq_inbox_blob_sha256",
            ),
        ),
        migrations.AddConstraint(
            model_name="evidenceitem",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", False)),
                fields=("proceeding", "label"),
                name="uniq_case_item_label",
            ),
        ),
        migrations.AddConstraint(
            model_name="evidenceitem",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", True)),
                fields=("label",),
                name="uniq_inbox_item_label",
            ),
        ),
        migrations.AddConstraint(
            model_name="labelalias",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", False)),
                fields=("proceeding", "label"),
                name="uniq_case_label_alias",
            ),
        ),
        migrations.AddConstraint(
            model_name="labelalias",
            constraint=models.UniqueConstraint(
                condition=models.Q(("proceeding__isnull", True)),
                fields=("label",),
                name="uniq_inbox_label_alias",
            ),
        ),
    ]
