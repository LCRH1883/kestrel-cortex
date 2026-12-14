"""Database-level guard: RestrictionChange rows are append-only. UPDATE and DELETE are refused.

The only opt-out is a transaction-local synthetic-data purge on DELETE
(``SET LOCAL caseorg.allow_synthetic_purge = 'on'``), matching ``binders.allow_purge`` so
``seed_demo --reset`` can remove synthetic restrictions while keeping real history intact.
UPDATE is always refused.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION review_guard_restriction_change_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND coalesce(current_setting('caseorg.allow_synthetic_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'restriction change rows are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER review_restrictionchange_append_only
    BEFORE UPDATE OR DELETE ON review_restrictionchange
    FOR EACH ROW EXECUTE FUNCTION review_guard_restriction_change_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS review_restrictionchange_append_only ON review_restrictionchange;
DROP FUNCTION IF EXISTS review_guard_restriction_change_append_only();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("review", "0005_backfill_restriction_changes"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
