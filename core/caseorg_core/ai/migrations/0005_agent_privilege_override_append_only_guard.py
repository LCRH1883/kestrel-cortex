"""Database-level guard: AgentPrivilegeOverride rows are append-only. UPDATE and DELETE are refused.

The only opt-out is a transaction-local synthetic-data purge on DELETE
(``SET LOCAL caseorg.allow_synthetic_purge = 'on'``), matching ``review.RestrictionChange`` so
``seed_demo --reset`` can remove synthetic overrides while keeping real history intact.
UPDATE is always refused.
"""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION ai_guard_agent_privilege_override_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND coalesce(current_setting('caseorg.allow_synthetic_purge', true), '') = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'agent privilege override rows are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ai_agentprivilegeoverride_append_only
    BEFORE UPDATE OR DELETE ON ai_agentprivilegeoverride
    FOR EACH ROW EXECUTE FUNCTION ai_guard_agent_privilege_override_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS ai_agentprivilegeoverride_append_only ON ai_agentprivilegeoverride;
DROP FUNCTION IF EXISTS ai_guard_agent_privilege_override_append_only();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0004_agent_runs_and_privilege_override"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
