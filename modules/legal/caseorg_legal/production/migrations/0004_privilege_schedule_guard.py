"""An approved privilege schedule and its rows are immutable (as frozen production editions, migration 0002).

The only way past is the transaction-local opt-in used to erase a whole case: SET LOCAL binders.allow_purge = 'on'
(``binders_purge_allowed()`` from binders migration 0002).
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION production_guard_schedule() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'approved' AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'privilege schedule % is approved and cannot be changed', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION production_guard_schedule_row() RETURNS trigger AS $$
DECLARE
    ids bigint[];
BEGIN
    IF TG_OP = 'INSERT' THEN
        ids := ARRAY[NEW.schedule_id];
    ELSIF TG_OP = 'UPDATE' THEN
        ids := ARRAY[OLD.schedule_id, NEW.schedule_id];
    ELSE
        ids := ARRAY[OLD.schedule_id];
    END IF;
    IF EXISTS (SELECT 1 FROM production_privilegeschedule s WHERE s.id = ANY(ids) AND s.status = 'approved')
       AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'privilege schedule is approved; its rows cannot be changed'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER production_schedule_approved_guard
    BEFORE UPDATE OR DELETE ON production_privilegeschedule
    FOR EACH ROW EXECUTE FUNCTION production_guard_schedule();

CREATE TRIGGER production_schedule_row_approved_guard
    BEFORE INSERT OR UPDATE OR DELETE ON production_privilegeschedulerow
    FOR EACH ROW EXECUTE FUNCTION production_guard_schedule_row();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS production_schedule_row_approved_guard ON production_privilegeschedulerow;
DROP TRIGGER IF EXISTS production_schedule_approved_guard ON production_privilegeschedule;
DROP FUNCTION IF EXISTS production_guard_schedule_row();
DROP FUNCTION IF EXISTS production_guard_schedule();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("production", "0003_privilege_schedule"),
        ("binders", "0002_frozen_edition_guard"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
