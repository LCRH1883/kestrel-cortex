"""Questions: selected items, the queue, cancelling, and hiding answers when a source is withdrawn."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from caseorg_core.ai.tests import PRIVILEGED_TEXT, PUBLIC_TEXT, ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.documents.models import UseGrant

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import providers as provider_service


def test_retrieval_narrows_to_the_selected_items_and_never_widens(ai_world):
    user = ai_world["user"]
    c1 = ai_world["C1"]
    everything = embedding_service.hybrid_retrieve(user, c1, "pending approval", destination="local_ai")
    assert {"EV-9501", "EV-9502"} <= {h["label"] for h in everything}

    only_public = embedding_service.hybrid_retrieve(user, c1, "pending approval", destination="local_ai", labels=["EV-9501"])
    assert only_public and {h["label"] for h in only_public} == {"EV-9501"}

    # A privileged item stays out for hosted AI even when it is the one selected.
    assert embedding_service.hybrid_retrieve(
        user, c1, "counsel recommends settling", destination="hosted_ai", labels=["EV-9502"]
    ) == []
    assert embedding_service.hybrid_retrieve(user, c1, "pending approval", labels=["EV-0000"]) == []


def test_question_records_its_selection(ai_world, monkeypatch):
    client = ai_world["client"]
    profile = AiProfile.objects.create(
        name="Local Ollama Scope", kind=AiProfile.Kind.LOCAL_OLLAMA, base_url="http://127.0.0.1:11434", model_id="m"
    )
    monkeypatch.setattr(provider_service, "async_task", lambda *a, **kw: None)
    monkeypatch.setattr(provider_service.transaction, "on_commit", lambda fn: fn())
    body = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What is pending?", "profile_id": profile.id, "labels": ["EV-9502", "EV-9501", " EV-9501 ", ""]},
        format="json",
    ).json()
    assert body["scope_labels"] == ["EV-9502", "EV-9501"]
    whole = client.post(
        "/api/proceedings/C1/ai/questions", {"question": "Anything?", "profile_id": profile.id}, format="json"
    ).json()
    assert whole["scope_labels"] == []


def test_a_question_about_selected_items_reads_all_their_text(ai_world, monkeypatch):
    """"Summarise EV-9501" shares no words with the text, yet the selection is read from the start; a privileged
    item selected for hosted AI still sends nothing."""
    user, c1 = ai_world["user"], ai_world["C1"]
    sent: list[list[dict]] = []

    def answer(self, profile, *, user, proceeding, question, passages, run_id, allowed_tools=None):
        assert allowed_tools == []
        sent.append(passages)
        return "Summary [EV-9501 v1 p.1]"

    monkeypatch.setattr(provider_service.LocalCompatibleAdapter, "answer", answer)
    local = AiProfile.objects.create(name="Local summary", kind=AiProfile.Kind.LOCAL_OLLAMA,
                                     base_url="http://127.0.0.1:9", model_id="m")
    q = AiQuestion.objects.create(user=user, proceeding=c1, profile=local, requested_destination="local_ai",
                                  question="Summarise EV-9501", scope_labels=["EV-9501"])
    provider_service._execute_question(q)
    assert q.status == AiQuestion.Status.OK
    assert [p["label"] for p in sent[0]] and {p["label"] for p in sent[0]} == {"EV-9501"}
    assert PUBLIC_TEXT.strip()[:40] in sent[0][0]["quote"]

    from caseorg_core.ai.services import item_text

    hosted_passages, complete = item_text.ordered_passages(user, c1, ["EV-9502"], "hosted_ai")
    assert hosted_passages == [] and complete
    local_passages, _ = item_text.ordered_passages(user, c1, ["EV-9502", "EV-9501"], "local_ai")
    assert [p["label"] for p in local_passages][:1] == ["EV-9502"]  # in the order asked for
    cut, complete = item_text.ordered_passages(user, c1, ["EV-9501", "EV-9502"], "local_ai", max_passages=1)
    assert len(cut) == 1 and not complete


def test_async_question_enqueues_task_and_handles_worker_failure(ai_world, monkeypatch):
    client = ai_world["client"]
    profile = AiProfile.objects.create(
        name="Local Ollama Async",
        kind=AiProfile.Kind.LOCAL_OLLAMA,
        base_url="http://127.0.0.1:11434",
        model_id="llama3.1:8b",
    )
    queued_calls: list[tuple] = []
    monkeypatch.setattr(provider_service, "async_task", lambda *a, **kw: queued_calls.append((a, kw)))
    monkeypatch.setattr(provider_service.transaction, "on_commit", lambda fn: fn())

    resp = client.post(
        "/api/proceedings/C1/ai/questions",
        {"question": "What is the approval status?", "profile_id": profile.id},
        format="json",
    )
    assert resp.status_code == 202, resp.content
    qid = resp.json()["id"]
    assert resp.json()["status"] == "queued"
    assert len(queued_calls) == 1
    assert queued_calls[0][0][0] == "caseorg_core.ai.services.providers.run_question_task"
    assert queued_calls[0][0][1] == qid

    with patch.object(
        provider_service.LocalCompatibleAdapter,
        "answer",
        side_effect=provider_service.ProviderError("Ollama down", AiQuestion.Status.PROVIDER_ERROR),
    ):
        provider_service.run_question_task(qid)

    poll = client.get(f"/api/proceedings/C1/ai/questions/{qid}")
    assert poll.status_code == 200
    assert poll.json()["status"] == "provider_error"
    assert "Ollama down" in poll.json()["error_detail"]
    assert poll.json()["finished_at"] is not None

    # Running the task a second time is a safe no-op once no longer queued.
    with patch.object(provider_service.LocalCompatibleAdapter, "answer", side_effect=AssertionError("should not re-run")):
        provider_service.run_question_task(qid)


def test_question_cancel_stops_only_a_waiting_question(ai_world, monkeypatch):
    client = ai_world["client"]
    profile = AiProfile.objects.create(
        name="Local Ollama Stop",
        kind=AiProfile.Kind.LOCAL_OLLAMA,
        base_url="http://127.0.0.1:11434",
        model_id="llama3.1:8b",
    )
    monkeypatch.setattr(provider_service, "async_task", lambda *a, **kw: None)
    monkeypatch.setattr(provider_service.transaction, "on_commit", lambda fn: fn())
    qid = client.post(
        "/api/proceedings/C1/ai/questions", {"question": "Stop me", "profile_id": profile.id}, format="json"
    ).json()["id"]

    resp = client.post(f"/api/proceedings/C1/ai/questions/{qid}/cancel")
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "cancelled"
    assert resp.json()["finished_at"] is not None

    # The worker never runs a stopped question, and stopping again is refused.
    with patch.object(provider_service.LocalCompatibleAdapter, "answer", side_effect=AssertionError("ran")):
        provider_service.run_question_task(qid)
    assert AiQuestion.objects.get(id=qid).status == AiQuestion.Status.CANCELLED
    assert client.post(f"/api/proceedings/C1/ai/questions/{qid}/cancel").status_code == 409
    assert client.post("/api/proceedings/C1/ai/questions/999999/cancel").status_code == 404


@pytest.mark.parametrize("change", ["delete", "hosted", "inactive"])
def test_queued_local_question_never_switches_to_hosted(ai_world, change):
    local = AiProfile.objects.create(name="Local queue", kind="local_ollama", model_id="m")
    AiProfile.objects.create(name="Hosted default", kind="openai", model_id="m", is_default=True)
    q = provider_service.enqueue_question(ai_world["user"], ai_world["C1"], "Synthetic", profile=local)
    if change == "inactive":
        q.user.is_active = False
        q.user.save(update_fields=["is_active"])
    elif change == "delete":
        local.delete()
    else:
        local.kind = "openai"
        local.save()
    with patch.object(provider_service, "adapter_for") as adapter:
        provider_service.run_question_task(q.pk)
        adapter.assert_not_called()
    q.refresh_from_db()
    assert q.status == "provider_error"


def test_revoked_source_hides_saved_answer(ai_world):
    q = AiQuestion.objects.create(
        user=ai_world["user"], proceeding=ai_world["C1"], question="Synthetic question",
        answer="Synthetic private answer", scope_labels=["EV-9501"], citations=[{"label": "EV-9501", "version": 1}],
    )
    url = f"/api/proceedings/C1/ai/questions/{q.pk}"
    client = ai_world["client"]
    assert client.get(url).json()["answer"] == q.answer
    assert UseGrant.objects.filter(acquisition__evidence_item__label="EV-9501").update(status="revoked")
    result = client.get(url).json()
    assert not result["citations"] and q.answer not in result["answer"]


def test_partial_selection_and_unmatched_citation(ai_world, monkeypatch):
    profile = AiProfile.objects.create(name="Synthetic", kind="local_ollama", model_id="m")
    q = AiQuestion.objects.create(
        user=ai_world["user"], proceeding=ai_world["C1"], profile=profile, requested_destination="local_ai",
        question="Summarise the selected material.", scope_labels=["EV-9501"],
    )
    monkeypatch.setattr(provider_service, "SCOPED_MAX_CHARS", 12)
    with patch.object(provider_service.LocalCompatibleAdapter, "answer", return_value="See [EV-9501 v1 p.99]") as ask:
        provider_service._execute_question(q)
    assert len(ask.call_args.kwargs["passages"][0]["quote"]) == 12
    result = ai_world["client"].get(f"/api/proceedings/C1/ai/questions/{q.pk}").json()
    assert "Only part" in result["answer"] and result["citations"] == []
    assert "No source link" in result["answer"]


@pytest.mark.parametrize("cite", [True, False])
def test_tool_only_source_revocation_hides_answer_in_list_and_detail(ai_world, monkeypatch, cite):
    profile = AiProfile.objects.create(name="Synthetic", kind="local_ollama", model_id="m")
    q = AiQuestion.objects.create(user=ai_world["user"], proceeding=ai_world["C1"], profile=profile,
                                  requested_destination="local_ai", question="Read another source")
    monkeypatch.setattr(embedding_service, "hybrid_retrieve", lambda *a, **kw: [
        {"label": "EV-9501", "version": 1, "page": 1, "quote": PUBLIC_TEXT},
    ])

    def answer(self, profile, *, user, proceeding, **kw):
        result = provider_service._dispatch("open_passage", {"label": "EV-9502"}, None,
                                            user=user, proceeding=proceeding, destination="local_ai")
        return result["text"] + (" [EV-9502 v1 p.1]" if cite else "")

    monkeypatch.setattr(provider_service.LocalCompatibleAdapter, "answer", answer)
    provider_service._execute_question(q)
    client = ai_world["client"]
    url = "/api/proceedings/C1/ai/questions"
    detail = client.get(f"{url}/{q.pk}").json()
    assert PRIVILEGED_TEXT in detail["answer"] and len(detail["citations"]) == int(cite)
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-9502").update(status="revoked")
    for path in [url, f"{url}/{q.pk}"]:
        response = client.get(path)
        assert response.status_code == 200 and PRIVILEGED_TEXT not in str(response.json())
        assert "no longer available" in str(response.json())


def test_legacy_whole_case_answer_cannot_expose_unrecorded_tool_text(ai_world):
    q = AiQuestion.objects.create(user=ai_world["user"], proceeding=ai_world["C1"], question="Earlier question",
                                  answer=PRIVILEGED_TEXT, citations=[{"label": "EV-9501", "version": 1}])
    result = ai_world["client"].get(f"/api/proceedings/C1/ai/questions/{q.pk}").json()
    assert "incomplete source history" in result["answer"] and not result["citations"]
