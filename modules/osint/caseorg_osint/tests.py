from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import Client, TestCase
from django.urls import resolve

from caseorg_core.workspaces.models import Matter

from .models import EvidenceReference, Investigation, ResearchEntry


class StandaloneWorkspaceTests(TestCase):
    def test_product_schema_and_routes(self):
        self.assertIs(resolve("/investigations/1/review").func, resolve("/investigations/1/evidence").func)
        self.assertIs(resolve("/investigations/1/search").func, resolve("/investigations/1/evidence").func)
        self.assertEqual(
            {app.label for app in apps.get_app_configs() if app.name.startswith("caseorg")},
            {"workspaces", "osint"},
        )
        tables = set(connection.introspection.table_names())
        self.assertIn("workspaces_matter", tables)
        self.assertIn("osint_investigation", tables)
        self.assertFalse(any(t.startswith(("cases_", "arguments_", "chronology_")) for t in tables))
        self.assertEqual(self.client.get("/api/health/ready").json(), {"ok": True, "product": "osint"})
        for url in ("/api/proceedings", "/api/claims", "/api/sync", "/mcp", "/c/C1/case"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_migrate_rejects_a_foreign_product_before_running(self):
        recorder = MigrationRecorder(connection)
        recorder.record_applied("cases", "0001_initial")
        applied = set(recorder.applied_migrations())
        with self.assertRaisesMessage(CommandError, "separate OSINT database"):
            call_command("migrate", verbosity=0, interactive=False)
        self.assertEqual(set(recorder.applied_migrations()), applied)

    def test_owner_setup_and_registers(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertTrue(browser.get("/api/auth/session").json()["needs_setup"])
        credentials = {"username": "analyst", "password": "synthetic-field-notebook"}

        def write(method, url, body):
            return getattr(browser, method)(
                url, body, content_type="application/json",
                headers={"X-CSRFToken": browser.cookies["osint_csrftoken"].value},
            )

        self.assertEqual(browser.post("/api/setup", credentials, content_type="application/json").status_code, 403)
        self.assertEqual(write("post", "/api/setup", credentials).status_code, 201)
        self.assertEqual(write("post", "/api/setup", credentials).status_code, 409)
        self.assertEqual(write("post", "/api/auth/logout", {}).status_code, 200)
        self.assertEqual(browser.get("/api/investigations").status_code, 403)
        self.assertEqual(write("post", "/api/auth/login", credentials).status_code, 200)
        inv = write("post", "/api/investigations", {"title": "Harbour notices", "question": "When was it amended?"})
        self.assertEqual(inv.status_code, 201)
        base = "/api/investigations/" + str(inv.json()["id"])
        self.assertEqual(inv.json()["workspace_id"], str(Matter.objects.get().pk))
        self.assertEqual(write("patch", base, {"scope": "December notices"}).json()["scope"], "December notices")

        references = {}
        for section, key in (("research", "entries"), ("evidence", "evidence")):
            url = f"{base}/{section}"
            self.assertEqual(browser.get(url).json()[key], [])
            bad = write("post", url, {"title": "Invalid link", "url": "ftp://example.org/item"})
            self.assertEqual(bad.status_code, 400)
            ref = write("post", url, {"title": "Correction", "url": "https://example.org/notice"})
            self.assertEqual(ref.status_code, 201)
            references[section] = f"{url}/{ref.json()['id']}"
            edit = write("patch", references[section], {"notes": "The public notice gives a later date."})
            self.assertEqual(edit.status_code, 200)
            self.assertEqual(browser.get(url).json()[key][0]["notes"], edit.json()["notes"])

        other = get_user_model().objects.create_user(username="second-analyst")
        self.client.force_login(other)
        self.assertEqual(self.client.get("/api/investigations").json()["investigations"], [])
        self.assertEqual(self.client.get(base).status_code, 404)
        for section, record_url in references.items():
            self.assertEqual(self.client.get(f"{base}/{section}").status_code, 404)
            self.assertEqual(self.client.patch(record_url, {"notes": "Changed"}, content_type="application/json").status_code, 404)
            self.assertEqual(self.client.delete(record_url).status_code, 404)
            self.assertEqual(write("delete", record_url, {}).status_code, 204)
        self.assertTrue(Investigation.objects.filter(scope="December notices").exists())
        self.assertFalse(EvidenceReference.objects.exists())
        self.assertFalse(ResearchEntry.objects.exists())
