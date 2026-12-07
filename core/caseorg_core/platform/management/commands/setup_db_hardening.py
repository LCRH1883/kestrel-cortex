"""Provision the non-superuser PostgreSQL application role and enable RLS.

    python manage.py setup_db_hardening
    python manage.py setup_db_hardening --app-role caseorg_app --app-password-env POSTGRES_APP_PASSWORD
    python manage.py setup_db_hardening --check

With ``--check``, prints the current DB role (``rolsuper``, ``rolbypassrls``)
and RLS status on all 5 sensitive tables, exiting 0 if hardened or 1 if not.
"""

from __future__ import annotations

import os
import sys

from django.core.management.base import BaseCommand
from django.db import connection

from caseorg_core.platform.rls import DEFAULT_APP_ROLE, SENSITIVE_TABLES, apply_rls, rls_status


class Command(BaseCommand):
    help = "Create/harden the non-superuser PostgreSQL app role and enable RLS on sensitive tables."

    def add_arguments(self, parser):
        parser.add_argument(
            "--app-role",
            default=os.environ.get("POSTGRES_APP_USER", DEFAULT_APP_ROLE),
            help=f"Non-superuser PostgreSQL role to provision (default: POSTGRES_APP_USER or '{DEFAULT_APP_ROLE}').",
        )
        parser.add_argument(
            "--app-password-env",
            default="POSTGRES_APP_PASSWORD",
            help="Environment variable holding the app role password (default: POSTGRES_APP_PASSWORD).",
        )
        parser.add_argument(
            "--check",
            action="store_true",
            help="Check current role privileges and RLS status without modifying the database; exit 0 if hardened else 1.",
        )

    def _print_status(self, status: dict) -> None:
        self.stdout.write(
            f"DB role: {status['current_user']} "
            f"(rolsuper={status['rolsuper']}, rolbypassrls={status['rolbypassrls']})"
        )
        for table in SENSITIVE_TABLES:
            info = status["tables"][table]
            policies = ", ".join(info["policies"]) or "none"
            state = "RLS ON" if info["rls_enabled"] else ("MISSING" if not info["exists"] else "RLS OFF")
            self.stdout.write(f"  {table}: {state} (policies: {policies})")
        self.stdout.write(
            f"Summary: {status['rls_enabled_count']}/{status['rls_total_count']} sensitive tables hardened; "
            f"hardened={status['hardened']}"
        )

    def handle(self, *args, **options):
        if options["check"]:
            status = rls_status(connection)
            self._print_status(status)
            if not status["hardened"]:
                sys.exit(1)
            return

        app_role = options["app_role"]
        pw_env = options["app_password_env"]
        app_password = os.environ.get(pw_env) or None

        status = apply_rls(connection, app_role=app_role, app_password=app_password)
        self.stdout.write(
            f"Provisioned non-superuser role '{app_role}' "
            f"(password={'set from ' + pw_env if app_password else 'unchanged'}) "
            f"and applied RLS policies."
        )
        self._print_status(status)
