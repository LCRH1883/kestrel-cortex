"""Evidence uses on chat messages: the chat anchor works with the ordinary evidence-use endpoints."""

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.chats.models import ChatSource
from caseorg_core.chats.tests import samples
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

PASSWORD = "a-long-test-password"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    get_user_model().objects.get(username="tester")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def chat(client):
    upload = SimpleUploadedFile("WhatsApp Chat with Sam Lee.txt", samples.WHATSAPP_ANDROID_CA.encode(),
                                content_type="text/plain")
    resp = client.post("/api/chats/import", {"files": [upload], "proceeding": "C1"}, format="multipart")
    assert resp.status_code == 200, resp.content
    label = resp.json()["results"][0]["label"]
    source = ChatSource.objects.get(version__evidence_item__label=label)
    run = source.version.extraction_runs.get(status=ExtractionRun.Status.PENDING)
    jobs.run_extraction(run.id)
    return label


def chat_anchor(client, label, from_seq, to_seq, code="C1"):
    return client.post(f"/api/proceedings/{code}/chats/{label}/anchor",
                       {"from_seq": from_seq, "to_seq": to_seq}, format="json")


def test_chat_anchor_becomes_evidence_and_filters_by_anchor(client, chat):
    a = chat_anchor(client, chat, 2, 4).json()
    b = chat_anchor(client, chat, 7, 7).json()
    resp = client.post("/api/proceedings/C1/evidence-uses",
                       {"claim": "A2", "anchor_id": a["id"], "direction": "supports", "explanation": "Late reply"},
                       format="json")
    assert resp.status_code == 201, resp.content
    use = resp.json()
    assert use["anchor_id"] == a["id"] and use["label"] == chat and use["page_start"] is None
    assert [s["block_key"] for s in use["segments"]] == ["m2", "m3", "m4"]
    assert use["locator_label"].startswith("lines")

    listed = client.get("/api/proceedings/C1/evidence-uses", {"anchors": f"{a['id']},{b['id']}"}).json()
    assert [u["id"] for u in listed] == [use["id"]]
    assert client.get("/api/proceedings/C1/evidence-uses", {"anchors": str(b["id"])}).json() == []
    assert client.get("/api/proceedings/C1/evidence-uses", {"anchors": "1,x"}).status_code == 400
    by_source = client.get("/api/proceedings/C1/evidence-uses", {"label": chat, "v": 1}).json()
    assert [u["id"] for u in by_source] == [use["id"]]


def test_chat_anchor_from_another_proceeding_cannot_be_used(client, chat):
    a = chat_anchor(client, chat, 2, 2).json()
    resp = client.post("/api/proceedings/C2/evidence-uses",
                       {"claim": "A2", "anchor_id": a["id"], "direction": "supports"}, format="json")
    assert resp.status_code == 404
    assert client.get("/api/proceedings/C2/evidence-uses", {"anchors": str(a["id"])}).json() == []
