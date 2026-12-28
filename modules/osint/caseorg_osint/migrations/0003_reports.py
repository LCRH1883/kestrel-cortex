from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("osint", "0002_originals")]
    operations = [
        migrations.CreateModel(
            name="Finding",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200)),
                ("body", models.TextField(max_length=8000)),
                ("confidence", models.CharField(
                    choices=[("unassessed", "Unassessed"), ("low", "Low"), ("medium", "Medium"), ("high", "High")],
                    default="unassessed", max_length=10,
                )),
                ("rationale", models.TextField(blank=True, max_length=2000)),
                ("investigation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="osint.investigation")),
            ],
        ),
        migrations.CreateModel(
            name="FindingCitation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(
                    choices=[("supports", "Supports"), ("contradicts", "Contradicts"), ("qualifies", "Qualifies")],
                    max_length=12,
                )),
                ("anchor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="osint.sourceanchor")),
                ("finding", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="citations",
                                              to="osint.finding")),
            ],
            options={
                "ordering": ("pk",),
                "constraints": [models.UniqueConstraint(fields=("finding", "anchor"), name="osint_unique_finding_anchor")],
            },
        ),
        migrations.CreateModel(
            name="ReportRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("manifest", models.JSONField()),
                ("preview_token", models.CharField(max_length=64)),
                ("pdf", models.BinaryField(editable=False)),
                ("investigation", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="osint.investigation")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("investigation", "preview_token"),
                                                            name="osint_unique_report_preview")]},
        ),
        migrations.RunSQL(
            """
                CREATE FUNCTION osint_guard_report_revision() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'Report revisions are immutable';
                END;
                $$;
                CREATE TRIGGER osint_report_revision_immutable BEFORE UPDATE OR DELETE ON osint_reportrevision
                    FOR EACH ROW EXECUTE FUNCTION osint_guard_report_revision();
            """,
            """
                DROP TRIGGER osint_report_revision_immutable ON osint_reportrevision;
                DROP FUNCTION osint_guard_report_revision();
            """,
        ),
    ]
