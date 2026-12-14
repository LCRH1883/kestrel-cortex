"""Database-level guard: activity-log rows are append-only. UPDATE and DELETE are refused from any client.

Like the frozen-binder guard (binders 0002), but with no way past it: the log is kept forever. Row triggers do not fire
on TRUNCATE, so test-database flushes and a restore (which drops the schema) still work.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION audit_guard_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'activity log rows are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_auditevent_append_only
    BEFORE UPDATE OR DELETE ON audit_auditevent
    FOR EACH ROW EXECUTE FUNCTION audit_guard_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS audit_auditevent_append_only ON audit_auditevent;
DROP FUNCTION IF EXISTS audit_guard_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [migrations.RunSQL(SQL, REVERSE)]
