"""Use each existing vault UUID as the primary key of its workspace.

Keeping storage_key a UUIDField preserves the vault layout and sync wire format.
Old programs, including bulk inserts and sync writers, can continue supplying
just the proceeding. Its workspace is materialized in the same transaction.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0012_membership"),
        ("workspaces", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
                CREATE FUNCTION cases_maintain_matter() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF TG_OP != 'DELETE' THEN
                        INSERT INTO workspaces_matter (id) VALUES (NEW.storage_key)
                        ON CONFLICT (id) DO NOTHING;
                    END IF;
                    IF TG_OP = 'DELETE' OR (TG_OP = 'UPDATE' AND OLD.storage_key IS DISTINCT FROM NEW.storage_key) THEN
                        DELETE FROM workspaces_matter
                        WHERE id = OLD.storage_key AND NOT EXISTS (
                            SELECT 1 FROM cases_proceeding WHERE storage_key = OLD.storage_key
                        );
                    END IF;
                    RETURN NULL;
                END;
                $$;

                -- AFTER fires only for actual inserts (including ON CONFLICT behavior).
                -- The name sorts before PostgreSQL's RI triggers for immediate FK checks.
                CREATE TRIGGER "00_cases_maintain_matter"
                AFTER INSERT OR UPDATE OF storage_key OR DELETE ON cases_proceeding
                FOR EACH ROW EXECUTE FUNCTION cases_maintain_matter();

                INSERT INTO workspaces_matter (id)
                SELECT storage_key FROM cases_proceeding ON CONFLICT (id) DO NOTHING;

                ALTER TABLE cases_proceeding ADD CONSTRAINT cases_proceeding_matter_fk
                FOREIGN KEY (storage_key) REFERENCES workspaces_matter (id)
                DEFERRABLE INITIALLY DEFERRED;
            """,
            reverse_sql="""
                ALTER TABLE cases_proceeding DROP CONSTRAINT cases_proceeding_matter_fk;
                DROP TRIGGER "00_cases_maintain_matter" ON cases_proceeding;
                DROP FUNCTION cases_maintain_matter();
            """,
        ),
    ]
