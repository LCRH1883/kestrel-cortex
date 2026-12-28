"""Each platform and settings action writes one activity-log row: backups, upgrades, account, AI, storage, speech,
chat languages and draft export. Synthetic data only; pg_dump is faked."""

import secrets
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.chats.models import ChatLanguageSetting
from caseorg_core.chats.services import language_settings, speech_models
from caseorg_core.documents import volumes
from caseorg_core.platform import backups, upgrade
from caseorg_core.platform.models import BackupRecord

pytestmark = pytest.mark.django_db
PASSWORD = secrets.token_urlsafe()


def only(action: str) -> AuditEvent:
    (event,) = AuditEvent.objects.filter(action=action)
    return event


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("owner", password=PASSWORD, is_staff=True)


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="owner", password=PASSWORD)
    return c


@pytest.fixture
def fake_pg_dump(monkeypatch, settings, tmp_path):
    settings.BACKUP_DIR = tmp_path / "backups"
    calls = {"ok": True}

    def run(cmd, **kwargs):
        if not calls["ok"]:
            return subprocess.CompletedProcess(cmd, 1, "", "synthetic failure")
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"synthetic dump")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(backups.processes.subprocess, "run", run)
    # Nothing real to read back; reading a dump is covered by platform/test_backup_check.py.
    monkeypatch.setattr("caseorg_core.platform.backup_check.dump_facts",
                        lambda *a, **k: {"counts": {"auth_user": 1}, "django_migrations": [], "documents_blob": []})
    return calls


def test_backup_made_downloaded_deleted_and_failed(client, user, fake_pg_dump):
    resp = client.post("/api/settings/backups/run")
    assert resp.status_code == 201, resp.content
    record = BackupRecord.objects.get(status=BackupRecord.Status.OK)
    made = only(actions.BACKUP_MADE)
    assert made.actor_id == user.id and made.target_id == str(record.id) and made.detail["trigger"] == "manual"

    assert client.get(f"/api/settings/backups/{record.id}/download").status_code == 200
    assert only(actions.BACKUP_DOWNLOADED).target_label == record.filename
    assert client.delete(f"/api/settings/backups/{record.id}").status_code == 200
    assert only(actions.BACKUP_DELETED).target_id == str(record.id)

    fake_pg_dump["ok"] = False
    with pytest.raises(backups.BackupError):
        backups.create_backup()
    failed = only(actions.BACKUP_FAILED)
    assert failed.actor_id is None and "pg_dump failed" in failed.detail["error"]


def test_backup_schedule_change(client):
    assert client.patch("/api/settings/backups/schedule", {"enabled": False, "retention_count": 9},
                       format="json").status_code == 200
    event = only(actions.SETTINGS_BACKUPS)
    assert event.detail["retention_count"] == 9 and event.detail["enabled"] is False


def test_app_upgrade_is_recorded_by_the_system(db):
    result = upgrade.Result(code=0, status="ok", message="done", from_version="0.1.0", to_version="0.2.0")
    upgrade._record(result, started=upgrade.timezone.now())
    event = only(actions.UPGRADE)
    assert event.actor_id is None and event.actor_label == "system"
    assert (event.detail["from_version"], event.detail["to_version"], event.detail["restored"]) == ("0.1.0", "0.2.0",
                                                                                                    False)


def test_password_change_never_keeps_the_password(client):
    resp = client.post("/api/settings/account/password",
                       {"current_password": PASSWORD, "new_password": "another-synthetic-pass-456"}, format="json")
    assert resp.status_code == 200, resp.content
    event = only(actions.ACCOUNT_PASSWORD)
    assert PASSWORD not in str(event.detail) and "another-synthetic" not in str(event.detail)


def test_ai_profile_token_and_agent_settings(client, monkeypatch):
    made = client.post("/api/ai/profiles", {"name": "Hosted", "kind": "anthropic", "model_id": "fake",
                                            "api_key_env": "SYNTH_KEY_ENV"}, format="json")
    assert made.status_code == 201, made.content
    pid = made.json()["id"]
    assert client.patch(f"/api/ai/profiles/{pid}", {"timeout_s": 90}, format="json").status_code == 200
    assert client.delete(f"/api/ai/profiles/{pid}").status_code == 200
    changes = [e.detail["change"] for e in AuditEvent.objects.filter(action=actions.SETTINGS_AI).order_by("id")]
    assert changes == ["profile_added", "profile_changed", "profile_deleted"]
    added = AuditEvent.objects.filter(action=actions.SETTINGS_AI).order_by("id").first()
    assert "api_key_env" in added.detail["fields"] and "SYNTH_KEY_ENV" not in str(added.detail)

    token = client.post("/api/ai/mcp-tokens", {"name": "agent", "destination": "local_ai"}, format="json")
    assert token.status_code == 201
    raw = token.json()["token"]
    assert client.post(f"/api/ai/mcp-tokens/{token.json()['id']}/revoke").status_code == 200
    rows = AuditEvent.objects.filter(action=actions.SETTINGS_AI, target_type="access token").order_by("id")
    assert [r.detail["change"] for r in rows] == ["token_created", "token_revoked"]
    assert raw not in str([r.detail for r in rows])

    assert client.patch("/api/settings/ai-agents", {"allow_web_search": True}, format="json").status_code == 200
    agents = AuditEvent.objects.get(action=actions.SETTINGS_AI, target_id="ai_agents")
    assert agents.detail["fields"] == ["allow_web_search"]


def test_storage_drive_added_and_removed(client, user, tmp_path, monkeypatch):
    mounts = tmp_path / "mounts"
    mounts.mkdir()
    monkeypatch.setattr(volumes, "mount_roots", lambda: [(mounts, 2)])
    drive = volumes.add_volume("Evidence-02", str(mounts / "disk2" / "cortex"), user)
    assert client.delete(f"/api/settings/storage/drives/{drive.id}").status_code == 200
    rows = AuditEvent.objects.filter(action=actions.SETTINGS_STORAGE).order_by("id")
    assert [(r.detail["change"], r.target_label) for r in rows] == [("drive_added", "Evidence-02"),
                                                                    ("drive_removed", "Evidence-02")]


def test_speech_and_chat_language_settings(client, user, monkeypatch):
    monkeypatch.setattr(speech_models, "adopt", lambda name, user: None)
    assert client.post("/api/settings/speech-models/small/check").status_code == 200
    assert only(actions.SETTINGS_SPEECH).detail == {"change": "check"}

    row = ChatLanguageSetting.load()
    row.languages = "en,ko"
    row.save()
    language_settings.clear(user)
    assert only(actions.SETTINGS_CHAT_LANGUAGES).detail == {"languages": "default"}
