"""Database-level guards.

- A frozen production edition and its entries are immutable (the binders BinderEdition pattern). The only way past
  is the transaction-local opt-in used to erase a whole case: SET LOCAL binders.allow_purge = 'on'
  (``binders_purge_allowed()`` from binders migration 0002, shared on purpose so one switch covers both).
- Redaction confirmations are append-only: UPDATE is always refused; DELETE only inside the synthetic-data purge
  (SET LOCAL caseorg.allow_synthetic_purge = 'on'), as for other append-only history.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION production_guard_edition() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'frozen' AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'production edition % is frozen and cannot be changed', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION production_guard_entry() RETURNS trigger AS $$
DECLARE
    ids bigint[];
BEGIN
    IF TG_OP = 'INSERT' THEN
        ids := ARRAY[NEW.edition_id];
    ELSIF TG_OP = 'UPDATE' THEN
        ids := ARRAY[OLD.edition_id, NEW.edition_id];
    ELSE
        ids := ARRAY[OLD.edition_id];
    END IF;
    IF EXISTS (SELECT 1 FROM production_productionedition e WHERE e.id = ANY(ids) AND e.status = 'frozen')
       AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'production edition is frozen; its entries cannot be changed'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER production_edition_frozen_guard
    BEFORE UPDATE OR DELETE ON production_productionedition
    FOR EACH ROW EXECUTE FUNCTION production_guard_edition();

CREATE TRIGGER production_entry_frozen_guard
    BEFORE INSERT OR UPDATE OR DELETE ON production_productionentry
    FOR EACH ROW EXECUTE FUNCTION production_guard_entry();

CREATE OR REPLACE FUNCTION production_guard_redaction_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND coalesce(current_setting('caseorg.allow_synthetic_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'redaction confirmations are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER production_redaction_append_only
    BEFORE UPDATE OR DELETE ON production_redactionconfirmation
    FOR EACH ROW EXECUTE FUNCTION production_guard_redaction_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS production_redaction_append_only ON production_redactionconfirmation;
DROP TRIGGER IF EXISTS production_entry_frozen_guard ON production_productionentry;
DROP TRIGGER IF EXISTS production_edition_frozen_guard ON production_productionedition;
DROP FUNCTION IF EXISTS production_guard_redaction_append_only();
DROP FUNCTION IF EXISTS production_guard_entry();
DROP FUNCTION IF EXISTS production_guard_edition();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("production", "0001_initial"),
        ("binders", "0002_frozen_edition_guard"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
