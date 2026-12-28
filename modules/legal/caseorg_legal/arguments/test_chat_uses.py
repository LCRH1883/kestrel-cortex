"""Evidence uses on chat messages: the chat anchor works with the ordinary evidence-use endpoints."""

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMessage, ChatSource
from caseorg_core.chats.tests import samples
from caseorg_core.documents.models import UseGrant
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
    assert use["locator_label"] == "messages 2–4"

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


def test_comparison_reports_only_permitted_evidence_uses_on_older_reading(client, chat):
    source = ChatSource.objects.get(version__evidence_item__label=chat)
    old = source.current_run
    uses = {}
    for seq, outcome in ((2, "same"), (3, "changed"), (4, "gone"), (7, "same")):
        anchor = chat_anchor(client, chat, seq, seq).json()["id"]
        case = "C2" if seq == 7 else "C1"
        if case == "C2":
            grant = UseGrant.objects.get(proceeding__code="C1", acquisition__evidence_item=source.version.evidence_item)
            UseGrant.objects.create(
                acquisition=grant.acquisition, proceeding=Proceeding.objects.get(code=case),
                status=UseGrant.Status.APPROVED,
            )
        response = client.post(
            f"/api/proceedings/{case}/evidence-uses",
            {"claim": "A2", "anchor_id": anchor, "direction": "supports"},
            format="json",
        )
        assert response.status_code == 201, response.content
        uses[seq] = (response.json()["id"], anchor, outcome)

    base = f"/api/proceedings/C1/chats/{chat}"
    assert client.patch(f"{base}/settings", {"reread": True}, format="json").status_code == 200
    new = source.version.extraction_runs.get(status=ExtractionRun.Status.PENDING)
    jobs.run_extraction(new.id)
    # Simulate a revised parser changing one reading and dropping a message boundary.
    ChatMessage.objects.filter(run=new, seq=3).update(body_text="Synthetic revised text")
    ChatMessage.objects.filter(run=new, seq=4).delete()

    response = client.get(f"{base}/changes")
    assert response.status_code == 200, response.content
    report = response.json()
    assert report["old"]["generation"] == old.generation
    assert report["new"]["generation"] == new.generation
    assert len(report["work"]) == 3
    for row, seq in zip(report["work"], (2, 3, 4), strict=True):
        use_id, anchor, outcome = uses[seq]
        assert (row["anchor_id"], row["from_seq"], row["to_seq"]) == (anchor, seq, seq)
        assert row["statuses"] == [outcome]
        assert row["notes"] == row["tags"] == row["events"] == 0
        assert row["uses"] == [
            {"id": use_id, "anchor_id": anchor, "claim": "A2", "target": "A2", "direction_label": "Supports"},
        ]
    original = client.get(f"{base}/annotations", {"gen": old.generation, "anchors": uses[4][1]})
    assert [row["anchor_id"] for row in original.json()] == [uses[4][1]]
