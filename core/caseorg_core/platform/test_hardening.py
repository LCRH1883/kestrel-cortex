"""Tests for PostgreSQL non-superuser hardening, Row-Level Security, and /api/health security check."""

from __future__ import annotations

from io import StringIO
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone
from psycopg import sql
from rest_framework.test import APIClient

from caseorg_core.platform.rls import (
    POLICY_NAME,
    SENSITIVE_TABLES,
    apply_rls,
    clear_rls_context,
    rls_context,
    rls_status,
    set_rls_context,
)
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import PrivilegeAssessment

PASSWORD = "a-long-test-password"


def _cleanup_role(role_name: str) -> None:
    """Revoke privileges and drop a temporary test role cleanly."""
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role_name])
        if cur.fetchone() is None:
            return
        role_ident = sql.Identifier(role_name)
        cur.execute("SELECT current_database()")
        db_ident = sql.Identifier(cur.fetchone()[0])
        cur.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                "REVOKE ALL ON TABLES FROM {}"
            ).format(role_ident)
        )
        cur.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                "REVOKE ALL ON SEQUENCES FROM {}"
            ).format(role_ident)
        )
        cur.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(role_ident))
        cur.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(role_ident))
        cur.execute(sql.SQL("REVOKE USAGE ON SCHEMA public FROM {}").format(role_ident))
        cur.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(db_ident, role_ident))
        cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(role_ident))


@pytest.mark.django_db(transaction=True)
def test_apply_rls_enables_rls_and_policies_on_all_sensitive_tables():
    status = apply_rls(connection)

    assert status["rls_total_count"] == len(SENSITIVE_TABLES) == 5
    assert status["rls_enabled_count"] == 5
    assert status["all_rls_enabled"] is True

    for table in SENSITIVE_TABLES:
        info = status["tables"][table]
        assert info["exists"] is True, f"{table} missing"
        assert info["rls_enabled"] is True, f"RLS not enabled on {table}"
        assert POLICY_NAME in info["policies"], f"Policy missing on {table}"

    # Idempotent when applied again.
    again = apply_rls(connection)
    assert again["rls_enabled_count"] == 5
    assert again["all_rls_enabled"] is True


@pytest.mark.django_db(transaction=True)
def test_non_superuser_role_enforces_rls_on_sensitive_table():
    User = get_user_model()
    user = User.objects.create_user(username=f"rls_user_{uuid.uuid4().hex[:8]}", password=PASSWORD)
    item = EvidenceItem.objects.create(
        label=f"RLS-{uuid.uuid4().hex[:8]}",
        title="Synthetic privileged memo",
        created_by=user,
        is_synthetic=True,
    )
    assessment = PrivilegeAssessment.objects.create(
        item=item,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="Synthetic private rationale",
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    role_name = f"caseorg_rls_test_{uuid.uuid4().hex[:10]}"
    try:
        apply_rls(connection, app_role=role_name)

        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))

                # Inspect role privileges while switched to the non-superuser role.
                role_status = rls_status(connection)
                assert role_status["current_user"] == role_name
                assert role_status["rolsuper"] is False
                assert role_status["rolbypassrls"] is False
                assert role_status["is_non_superuser"] is True
                assert role_status["hardened"] is True

                # Without caseorg.actor_id, RLS blocks all rows.
                clear_rls_context(cur)
                cur.execute("SELECT id FROM review_privilegeassessment")
                assert cur.fetchall() == []

                # With actor_id set, the expected row is visible.
                set_rls_context(cur, actor_id=user.id, destination="local_ai")
                cur.execute("SELECT id FROM review_privilegeassessment WHERE id = %s", [assessment.id])
                assert cur.fetchall() == [(assessment.id,)]

                # Clearing context blocks access again.
                clear_rls_context(cur)
                cur.execute("SELECT id FROM review_privilegeassessment")
                assert cur.fetchall() == []

                # Trusted bypass context allows service-level queries.
                set_rls_context(cur, bypass=True)
                cur.execute("SELECT id FROM review_privilegeassessment WHERE id = %s", [assessment.id])
                assert cur.fetchall() == [(assessment.id,)]
    finally:
        _cleanup_role(role_name)


@pytest.mark.django_db(transaction=True)
def test_setup_db_hardening_check_command_reports_role_and_tables():
    apply_rls(connection)
    out = StringIO()
    try:
        call_command("setup_db_hardening", "--check", stdout=out)
        code = 0
    except SystemExit as exc:
        code = exc.code

    output = out.getvalue()
    assert "DB role:" in output
    for table in SENSITIVE_TABLES:
        assert table in output
        assert "RLS ON" in output

    # In the test environment, exit code matches whether the active DB role is non-superuser.
    expected_code = 0 if rls_status(connection)["hardened"] else 1
    assert code == expected_code


@pytest.mark.django_db(transaction=True)
def test_health_endpoint_includes_database_security_check():
    apply_rls(connection)
    User = get_user_model()
    username = f"health_sec_{uuid.uuid4().hex[:8]}"
    User.objects.create_user(username=username, password=PASSWORD)
    client = APIClient()
    assert client.login(username=username, password=PASSWORD)

    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "database_security" in body["checks"]
    sec = body["checks"]["database_security"]
    assert sec["ok"] is True
    assert sec["status"] in ("ok", "warn")
    assert isinstance(sec["user"], str) and sec["user"]
    assert isinstance(sec["rolsuper"], bool)
    assert isinstance(sec["rolbypassrls"], bool)
    assert sec["rls_enabled"] == 5
    assert sec["rls_total"] == 5
    assert "RLS enabled on 5/5 sensitive tables" in sec["detail"]


@pytest.mark.django_db(transaction=True)
def test_non_superuser_role_can_setval_sequence_and_use_rls_context():
    User = get_user_model()
    user = User.objects.create_user(username=f"rls_seq_{uuid.uuid4().hex[:8]}", password=PASSWORD)
    item = EvidenceItem.objects.create(
        label=f"SEQ-{uuid.uuid4().hex[:8]}",
        title="Synthetic sequence test",
        created_by=user,
        is_synthetic=True,
    )
    assessment = PrivilegeAssessment.objects.create(
        item=item,
        state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.SOLICITOR_CLIENT],
        private_rationale="Synthetic rationale",
        reviewer=user,
        reviewed_at=timezone.now(),
    )

    role_name = f"caseorg_seq_test_{uuid.uuid4().hex[:10]}"
    try:
        apply_rls(connection, app_role=role_name)
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
                cur.execute("SELECT last_value FROM evidence_label_seq")
                current_val = cur.fetchone()[0]
                cur.execute("SELECT setval('evidence_label_seq', %s)", [current_val])

                clear_rls_context(cur, local=False)
                cur.execute("SELECT id FROM review_privilegeassessment WHERE id = %s", [assessment.id])
                assert cur.fetchall() == []

                with rls_context(actor_id=user.id):
                    cur.execute("SELECT id FROM review_privilegeassessment WHERE id = %s", [assessment.id])
                    assert cur.fetchall() == [(assessment.id,)]

                # Exiting rls_context restores the cleared state.
                cur.execute("SELECT id FROM review_privilegeassessment WHERE id = %s", [assessment.id])
                assert cur.fetchall() == []
    finally:
        _cleanup_role(role_name)
