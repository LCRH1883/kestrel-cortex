"""Each evidence-side action writes one activity-log row, through the real service or API.

Imports (file, mail, chat), privilege, chat not-for-court marks, restrictions, use grants and AI. Synthetic data only;
the AI is a fake adapter, so nothing leaves the test."""

import io

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import providers
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.tests import samples as S
from caseorg_core.chats.tests.test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents.models import UseGrant
from caseorg_core.review import grants, services
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.review.tests import imp, pdf

pytestmark = pytest.mark.django_db
SECRET_WORDS = "zebracanteloupe"


def only(action: str) -> AuditEvent:
    (event,) = AuditEvent.objects.filter(action=action)
    return event


@pytest.fixture
def c1(user):  # noqa: F811
    return Proceeding.objects.get(code="C1")


@pytest.fixture
def item(user, c1):  # noqa: F811
    return imp(user, pdf(f"Synthetic letter {SECRET_WORDS}"), c1, "letter.pdf").acquisition


def test_file_import(item, user, c1):  # noqa: F811
    event = only(actions.EVIDENCE_IMPORTED)
    assert (event.actor_id, event.proceeding_id, event.target_label) == (user.id, c1.id, item.evidence_item.label)
    assert event.detail["filename"] == "letter.pdf" and event.detail["version"] == 1
    assert SECRET_WORDS not in str(event.detail)


def test_mail_import(user, c1):  # noqa: F811
    raw = (b"From: a@example.invalid\r\nTo: b@example.invalid\r\nSubject: Synthetic\r\n"
           b"Date: Mon, 2 Mar 2026 10:00:00 +0000\r\nMessage-ID: <m1@example.invalid>\r\n"
           b"Content-Type: text/plain; charset=utf-8\r\n\r\n" + SECRET_WORDS.encode() + b"\r\n")
    import_mail_file(user=user, stream=io.BytesIO(raw), filename="m.eml", request_id="audit-mail-1",
                     options=MailOptions(proceeding=c1, custodian="a@example.invalid", synthetic=True))
    event = AuditEvent.objects.filter(action=actions.EVIDENCE_IMPORTED).first()
    assert event.detail["kind"] == "email" and event.proceeding_code == "C1"
    assert SECRET_WORDS not in str(event.detail)


def test_chat_import_marks_and_ai_run(client, user, monkeypatch):  # noqa: F811
    result = upload(client, S.WHATSAPP_ANDROID_CA, timezone=VAN, self_name="Sam Lee")
    process(source_for(result["label"]))
    imported = only(actions.EVIDENCE_IMPORTED)
    assert imported.target_label == result["label"] and imported.detail["kind"] == "chat"

    made = client.post(f"{chat_base(result['label'])}/marks", {"from_seq": 1, "to_seq": 2, "reason": SECRET_WORDS},
                       format="json")
    assert made.status_code == 201, made.content
    removed = client.delete(f"{chat_base(result['label'])}/marks/{made.json()['id']}", {"reason": "x"}, format="json")
    assert removed.status_code == 200, removed.content
    set_, gone = only(actions.CHAT_MARK_SET), only(actions.CHAT_MARK_REMOVED)
    assert (set_.detail["from_message"], set_.detail["to_message"]) == (1, 2) and gone.target_label == result["label"]
    assert SECRET_WORDS not in str(set_.detail)

    AiProfile.objects.create(name="Fake local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                             base_url="http://127.0.0.1:9", model_id="fake-model", is_default=True)
    resp = client.post(f"{chat_base(result['label'])}/assist", {}, format="json")
    assert resp.status_code == 202, resp.content
    run = only(actions.AI_RUN)
    assert run.detail["hosted"] is False and run.detail["profile"] == "Fake local"
    assert run.detail["run"] == resp.json()["run_id"] and run.proceeding_code == "C1"


def test_privilege_assessment(item, user, c1):  # noqa: F811
    services.record_assessment(item=item.evidence_item, user=user, state=PrivilegeAssessment.State.ASSERTED,
                               private_rationale=SECRET_WORDS, proceeding=c1)
    event = only(actions.PRIVILEGE_SET)
    assert (event.detail["from"], event.detail["to"]) == (None, "asserted")
    assert SECRET_WORDS not in str(event.detail)


def test_restriction_added_and_lifted(client, item):  # noqa: F811
    label = item.evidence_item.label
    made = client.post("/api/restrictions", {"label": label, "category": "sealed", "proceedings": ["C1"],
                                             "basis": SECRET_WORDS}, format="json")
    assert made.status_code == 201, made.content
    assert client.post(f"/api/restrictions/{made.json()['id']}/lift", {"reason": "x"}, format="json").status_code == 200
    added, lifted = only(actions.RESTRICTION_ADDED), only(actions.RESTRICTION_LIFTED)
    assert added.target_label == label and added.detail["category"] == "sealed" and added.proceeding_code == "C1"
    assert lifted.detail["restriction"] == made.json()["id"] and SECRET_WORDS not in str(added.detail)


def test_grant_revoke_and_approve(item, user, c1):  # noqa: F811
    grant = UseGrant.objects.get(acquisition=item, proceeding=c1)
    grants.revoke(grant, reason=SECRET_WORDS, user=user)
    grants.approve(grant, reason="again", user=user)
    revoked, approved = only(actions.GRANT_REVOKED), only(actions.GRANT_APPROVED)
    assert (revoked.detail["from"], revoked.detail["to"]) == ("approved", "revoked")
    assert approved.detail["to"] == "approved" and approved.proceeding_code == "C1"
    assert SECRET_WORDS not in str(revoked.detail)


def test_ai_question_records_what_was_sent_and_where(user, c1, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    profile = AiProfile.objects.create(name="Fake hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                       model_id="fake", api_key_env="AUDIT_TEST_KEY")
    monkeypatch.setenv("AUDIT_TEST_KEY", "synthetic-not-a-key")
    monkeypatch.setattr(providers.embedding_service, "hybrid_retrieve", lambda *a, **k: [
        {"label": "EV-1", "version": 1, "page": 1, "quote": "Made-up words of a letter."}])

    def refuse(self, profile, **kwargs):
        raise providers.ProviderError("offline in tests", status_code="provider_error")

    monkeypatch.setattr(type(providers.adapter_for(profile)), "answer", refuse)
    queued = []
    monkeypatch.setattr(providers, "async_task", lambda task, pk, **kwargs: queued.append((task, pk)))
    with django_capture_on_commit_callbacks(execute=True):
        question = providers.enqueue_question(user, c1, f"What about {SECRET_WORDS}?", profile=profile)
    assert queued == [("caseorg_core.ai.services.providers.run_question_task", question.pk)]
    providers.run_question_task(question.pk)
    event = only(actions.AI_QUESTION)
    assert event.detail["hosted"] is True and event.detail["provider"] == "anthropic" and event.detail["passages"] == 1
    assert SECRET_WORDS not in str(event.detail) and "synthetic-not-a-key" not in str(event.detail)
