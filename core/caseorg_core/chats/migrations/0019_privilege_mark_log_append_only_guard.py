"""Database-level guard: ChatPrivilegeMarkLog rows are append-only. UPDATE and DELETE are refused."""

from django.db import migrations

SQL = r"""
CREATE OR REPLACE FUNCTION chats_guard_privilege_mark_log_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'chat privilege mark log rows are append-only; they cannot be changed or deleted'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER chats_chatprivilegemarklog_append_only
    BEFORE UPDATE OR DELETE ON chats_chatprivilegemarklog
    FOR EACH ROW EXECUTE FUNCTION chats_guard_privilege_mark_log_append_only();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS chats_chatprivilegemarklog_append_only ON chats_chatprivilegemarklog;
DROP FUNCTION IF EXISTS chats_guard_privilege_mark_log_append_only();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("chats", "0018_chat_language_setting"),
    ]

    operations = [migrations.RunSQL(SQL, REVERSE)]
