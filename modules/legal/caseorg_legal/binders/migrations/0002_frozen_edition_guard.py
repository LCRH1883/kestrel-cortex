"""Database-level guard: a frozen binder edition, its leaves and placements are immutable.

The only way past the guard is an explicit, transaction-local opt-in used by
the synthetic-data purge: SET LOCAL binders.allow_purge = 'on'.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION binders_purge_allowed() RETURNS boolean AS $$
BEGIN
    RETURN coalesce(current_setting('binders.allow_purge', true), '') = 'on';
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION binders_guard_edition() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'frozen' AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'binder edition % is frozen and cannot be changed', OLD.id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION binders_guard_child() RETURNS trigger AS $$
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
    IF EXISTS (SELECT 1 FROM binders_binderedition e WHERE e.id = ANY(ids) AND e.status = 'frozen')
       AND NOT binders_purge_allowed() THEN
        RAISE EXCEPTION 'binder edition is frozen; its leaves and placements cannot be changed'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER binders_edition_frozen_guard
    BEFORE UPDATE OR DELETE ON binders_binderedition
    FOR EACH ROW EXECUTE FUNCTION binders_guard_edition();

CREATE TRIGGER binders_leaf_frozen_guard
    BEFORE INSERT OR UPDATE OR DELETE ON binders_binderleaf
    FOR EACH ROW EXECUTE FUNCTION binders_guard_child();

CREATE TRIGGER binders_placement_frozen_guard
    BEFORE INSERT OR UPDATE OR DELETE ON binders_binderplacement
    FOR EACH ROW EXECUTE FUNCTION binders_guard_child();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS binders_placement_frozen_guard ON binders_binderplacement;
DROP TRIGGER IF EXISTS binders_leaf_frozen_guard ON binders_binderleaf;
DROP TRIGGER IF EXISTS binders_edition_frozen_guard ON binders_binderedition;
DROP FUNCTION IF EXISTS binders_guard_child();
DROP FUNCTION IF EXISTS binders_guard_edition();
DROP FUNCTION IF EXISTS binders_purge_allowed();
"""


class Migration(migrations.Migration):
    dependencies = [("binders", "0001_initial")]

    operations = [migrations.RunSQL(SQL, REVERSE)]
