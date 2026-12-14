"""Database-level guard: UseGrantChange rows are append-only. UPDATE and DELETE are refused.

The only opt-out is a transaction-local synthetic-data purge on DELETE
(``SET LOCAL caseorg.allow_synthetic_purge = 'on'``), matching ``binders.allow_purge`` so
``seed_demo --reset`` can remove synthetic grants while keeping real history intact.
UPDATE is always refused.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION documents_guard_use_grant_change_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND coalesce(current_setting('caseorg.allow_synthetic_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'use grant change rows are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER documents_usegrantchange_append_only
    BEFORE UPDATE OR DELETE ON documents_usegrantchange
    FOR EACH ROW EXECUTE FUNCTION documents_guard_use_grant_change_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS documents_usegrantchange_append_only ON documents_usegrantchange;
DROP FUNCTION IF EXISTS documents_guard_use_grant_change_append_only();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("documents", "0010_backfill_initial_use_grant_changes"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
