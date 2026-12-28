"""Settings → Diagnostics → Copy report: useful facts, and never a name, a file name, an address or a token."""

import json
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.platform import diagnostics_report
from caseorg_core.platform.models import BackupRecord
from caseorg_core.sync.models import SyncConflict, SyncPeer

pytestmark = pytest.mark.django_db

SECRETS = ("Halden", "Kim-Payslip", "KIMCASE", "EV-7741", "lena@example.test", "cxs_planted-token", "192.168.7.44",
           "office-nas", "/tmp/synthetic-home", "Annex", "sk-planted")
PASSWORD = "synthetic-only-Pass-1"


@pytest.fixture
def planted(tmp_path, settings):
    """A name, a file name, an address or a token in every free-text place the report could reach."""
    settings.DATA_DIR = tmp_path
    settings.ERROR_LOG_PATH = tmp_path / "logs" / "errors.jsonl"
    (tmp_path / "logs").mkdir()
    entries = [
        {"at": "2026-12-24T09:12:00+00:00", "reference": "E-20261224-ab12cd", "kind": "server_error", "method": "GET",
         "path": "/api/proceedings/KIMCASE/evidence/EV-7741", "error": "ValueError",
         "where": "caseorg_core/documents/api.py:117"},
        {"at": "Lena Halden", "reference": "E-Halden", "kind": "Halden", "method": "Halden",
         "path": "/c/KIMCASE/evidence/Kim-Payslip.pdf", "error": "Lena Halden: Kim-Payslip.pdf",
         "where": "/tmp/synthetic-home/caseorg_core/x.py:1"},
        {"at": "2026-12-24T09:13:00+00:00", "reference": "", "kind": "server_error", "method": "POST",
         "path": "/api/no-such/lena@example.test", "error": "", "where": "", "extra": "cxs_planted-token"},
        "Halden",
    ]
    settings.ERROR_LOG_PATH.write_text("".join(json.dumps(e) + "\n" for e in entries))
    (tmp_path / "logs" / "desktop.log").write_text(
        "[2026-12-24T08:00:00.123456+00:00] [watchdog] The database stopped (exited due to SIGKILL | sent by zsh[78999] "
        "in /tmp/synthetic-home); starting it again.\n"
        "[2026-12-24T08:01:00+00:00] [watchdog] Could not restart the local server: cannot open /tmp/synthetic-home/Annex\n"
        "[2026-12-24T08:02:00+00:00] [watchdog] Lena Halden did something\n"
        "[2026-12-24T08:03:00+00:00] opened Kim-Payslip.pdf\n")
    case = Proceeding.objects.create(code="KIMCASE", title="Halden v. Annex")
    lena = get_user_model().objects.create_user("lena@example.test")
    item = EvidenceItem.objects.create(proceeding=case, label="EV-7741", title="Kim-Payslip.pdf", created_by=lena)
    blob = Blob.objects.create(sha256="c" * 64, size=1, relative_path="blobs/cc/cc/" + "c" * 64, media_type="application/pdf")
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name="Kim-Payslip.pdf", kind="pdf",
                                             created_by=lena)
    ExtractionRun.objects.create(version=version, generation=1, profile="x", status="failed", failed_step="ocr",
                                 error="Kim-Payslip.pdf could not be read")
    SyncPeer.objects.create(pk=1, server_url="http://192.168.7.44:5173", hub_name="office-nas",
                            hub_replica_uuid="01890000-0000-7000-8000-000000000001", device_token="cxs_planted-token",
                            status="error", status_detail="office-nas said Kim-Payslip.pdf is damaged")
    SyncConflict.objects.create(table_name="cases_proceeding", model_label="cases.Proceeding", op="U",
                                row_uuid="01890000-0000-7000-8000-000000000002", server_fields={"title": "Halden"},
                                desktop_fields={"title": "Annex"}, changed_fields=["title"])
    BackupRecord.objects.create(stamp="x", status="failed", filename="Kim-Payslip.tar.gz", directory="/tmp/synthetic-home/b",
                                detail="No space left on /tmp/synthetic-home")
    return case


def _login(staff):
    get_user_model().objects.create_user("Halden", password=PASSWORD, is_staff=staff)
    client = Client()
    assert client.login(username="Halden", password=PASSWORD)
    return client


def test_the_report_holds_facts_and_none_of_the_planted_words(planted):
    answer = _login(True).get("/api/settings/diagnostics/report")
    assert answer.status_code == 200 and answer["Content-Type"].startswith("text/plain")
    text = answer.content.decode()
    for word in SECRETS:
        assert word.lower() not in text.lower(), word
    assert "2026-12-24 09:12:00 | E-20261224-ab12cd | something went wrong | GET " \
           "/api/proceedings/<code>/evidence/<label> | ValueError | caseorg_core/documents/api.py:117" in text
    assert "unknown time | no reference | other | other " in text  # the odd entry stays, without its words
    assert "POST unknown address | unknown error | outside the app's code" in text
    assert "2026-12-24 08:00:00 | The database stopped (SIGKILL)" in text
    assert "2026-12-24 08:01:00 | Could not restart the local server\n" in text
    assert "2026-12-24 08:02:00 | Other\n" in text
    assert "failed, step ocr: 1" in text
    assert "State: Error, protocol 2" in text and re.search(r"Conflicts, [a-z ]+: 1\n", text)
    assert "Schema: up to date, s-" in text and "Could not be read" not in text
    assert re.search(r"Last: [-\d: ]+, failed\n", text)


def test_only_staff_get_the_report(planted):
    assert Client().get("/api/settings/diagnostics/report").status_code in (401, 403)
    assert _login(False).get("/api/settings/diagnostics/report").status_code == 403


def test_an_empty_installation_and_a_part_that_fails(tmp_path, monkeypatch):
    with override_settings(DATA_DIR=None, ERROR_LOG_PATH=tmp_path / "none.jsonl"):
        text = diagnostics_report.build()
        assert "Not connected to a server" in text and "Last: none" in text and "Could not be read" not in text

        def broken():
            raise RuntimeError("Lena Halden")

        monkeypatch.setattr(diagnostics_report, "_sync", broken)
        text = diagnostics_report.build()
        assert "Sync\n  Could not be read" in text and "Halden" not in text and "Backups" in text
