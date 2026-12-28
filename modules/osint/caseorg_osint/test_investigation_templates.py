from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .models import Investigation, WorkItem


class InvestigationTemplateTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="synthetic-template-owner")
        self.client.force_login(self.owner)

    def create(self, **fields):
        return self.client.post("/api/investigations", {"title": "Harbour review", **fields},
                                content_type="application/json")

    def test_owned_checklist_creates_independent_tasks(self):
        url = "/api/investigation-templates"
        response = self.client.post(url, {"name": "Shipping", "tasks": ["Check port", "Review log"]},
                                    content_type="application/json")
        key = next(k for k in response.json()["templates"] if k.startswith("custom-"))
        self.client.force_login(get_user_model().objects.create_user(username="elsewhere"))
        self.assertEqual(self.create(template=key).status_code, 400)
        self.client.force_login(self.owner)
        self.assertEqual(self.create(template=key, task_keys=["1"]).status_code, 201)
        self.assertEqual(self.client.delete(url + "?id=" + key[7:]).status_code, 200)
        self.assertEqual(WorkItem.objects.get().title, "Review log")

    def test_template_preview_matches_new_investigation_and_work_list(self):
        response = self.client.get("/api/investigation-templates")
        self.assertIn("no-store", response["Cache-Control"])
        templates = response.json()["templates"]
        self.assertEqual(set(templates), {"person", "company", "website"})
        for key, template in templates.items():
            with self.subTest(key=key):
                response = self.create(template=key)
                self.assertEqual(response.status_code, 201, response.content)
                record = response.json()
                self.assertEqual(record["question"], template["question"])
                self.assertEqual(record["scope"], template["scope"])
                self.assertNotIn("template", record)
                base = f"/api/investigations/{record['id']}"
                dashboard = self.client.get(base + "/dashboard").json()
                self.assertFalse(any(n for k, n in dashboard["counts"].items() if k != "work"))
                self.assertEqual(dashboard["work"]["total"], len(template["tasks"]))
                items = self.client.get(base + "/work").json()["items"]
                self.assertEqual([{"title": row["title"], "next_step": row["next_step"]} for row in items],
                                 list(template["tasks"].values()))
                for row in items:
                    self.assertEqual((row["kind"], row["status"], row["citation_count"]), ("task", "open", 0))
                    self.assertIsNone(row["due_on"])
                    self.assertIsNone(row["follow_up_on"])

    def test_edited_prompts_and_selected_tasks_are_independent_and_owner_scoped(self):
        selection = {"template": "company", "task_keys": ["status"], "question": "Is the firm active?", "scope": ""}
        first, second = self.create(**selection).json(), self.create(**selection).json()
        self.assertEqual((first["question"], first["scope"]), ("Is the firm active?", ""))
        self.assertNotEqual(first["workspace_id"], second["workspace_id"])
        task = WorkItem.objects.get(investigation=first["id"])
        other = WorkItem.objects.get(investigation=second["id"])
        self.assertNotEqual(task.request_id, other.request_id)
        base = f"/api/investigations/{first['id']}"
        url = f"{base}/work/{task.pk}"
        self.assertEqual(self.client.get(base + "/search", {"q": "latest filing"}).json()["total"], 1)
        changed = self.client.patch(url, {"revision": 1, "status": "done"}, content_type="application/json")
        self.assertEqual(changed.json()["status"], "done")
        other.refresh_from_db()
        self.assertEqual(other.status, "open")
        self.client.force_login(get_user_model().objects.create_user(username="synthetic-template-other"))
        self.assertEqual(self.client.get(base + "/work").status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_blank_and_explicitly_empty_checklists(self):
        blank = self.create().json()
        self.assertEqual((blank["question"], blank["scope"]), ("", ""))
        custom = self.create(template="person", question="", task_keys=[]).json()
        self.assertEqual(custom["question"], "")
        self.assertTrue(custom["scope"])
        self.assertFalse(WorkItem.objects.exists())

    def test_invalid_selection_and_unauthenticated_requests_leave_no_workspace(self):
        for fields in ({"template": "unknown"}, {"task_keys": ["roles"]},
                       {"template": "person", "task_keys": ["control"]},
                       {"template": "person", "task_keys": ["roles", "roles"]},
                       {"template": "company", "task_keys": [{"anchor_ids": [1]}]}):
            with self.subTest(fields=fields):
                self.assertEqual(self.create(**fields).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get("/api/investigation-templates").status_code, 403)
        self.assertEqual(self.create(template="website").status_code, 403)
        self.assertFalse(Matter.objects.exists())

    def test_editing_cannot_reapply_a_template(self):
        record = self.create(template="website", task_keys=["compare"]).json()
        url = f"/api/investigations/{record['id']}"
        for fields in ({"template": "person"}, {"task_keys": []}):
            self.assertEqual(self.client.patch(url, fields, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(url).json(), record)
        self.assertEqual(self.client.patch(url, {"scope": "Two pages"}, content_type="application/json").status_code, 200)
        self.assertEqual(WorkItem.objects.count(), 1)

    def test_failed_task_insert_rolls_back_investigation_and_workspace(self):
        with patch.object(WorkItem.objects, "bulk_create", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                self.create(template="company")
        self.assertFalse(Matter.objects.exists())
        self.assertFalse(Investigation.objects.exists())
        self.assertFalse(WorkItem.objects.exists())
