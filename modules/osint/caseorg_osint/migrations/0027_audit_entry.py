from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("osint", "0026_analyst_tools")]
    operations = [
        migrations.CreateModel(
            name="AuditEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("owner_id", models.PositiveBigIntegerField()),
                ("investigation_id", models.PositiveBigIntegerField()),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                ("action", models.CharField(max_length=120)),
                ("references", models.JSONField(default=dict)),
            ],
            options={"indexes": [models.Index(fields=["owner_id", "investigation_id", "-id"], name="osint_action_history")]},
        ),
        migrations.RunSQL("""
            CREATE FUNCTION osint_protect_audit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Audit entries are append-only';
            END; $$;
            CREATE TRIGGER osint_immutable_audit BEFORE UPDATE OR DELETE ON osint_auditentry
                FOR EACH ROW EXECUTE FUNCTION osint_protect_audit();
        """, """
            DROP TRIGGER osint_immutable_audit ON osint_auditentry;
            DROP FUNCTION osint_protect_audit();
        """),
    ]
