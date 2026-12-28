"""Suggest edits to a Word draft: only edits that match the draft once (and leave quotations alone) are kept, a draft
quoting a privileged source never goes to hosted AI, and accepting adds the edits as tracked changes. Synthetic world
from test_ai_tools."""

import io
import json

import docx
import pytest

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import providers
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts import wordfile
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument

from .models import SuggestionRun
from .services import suggestion_runs
from .test_ai_tools import w  # noqa: F401 - pytest fixture

QUOTE = "Access was suspended on 1 May."


@pytest.fixture
def run_sync(monkeypatch):
    monkeypatch.setattr(suggestion_runs, "enqueue", suggestion_runs.execute)


def _word(w, *, quote_anchor=None) -> WorkingDocument:
    d = docx.Document()
    d.add_paragraph("The respondent failed to pay the invoice.")
    d.add_paragraph(QUOTE)
    d.add_paragraph("We ask the court to order payment.")
    buf = io.BytesIO()
    d.save(buf)
    data = buf.getvalue()
    doc = draft_services.create_document(
        proceeding=w["x1"], user=w["user"], title="Reply", content=wordfile.extract_text(data),
        origin=WorkingDocument.Origin.BLANK, document_format=WorkingDocument.Format.DOCX, data=data,
        kind=WorkingDocument.Kind.DRAFT,
    )
    anchor = quote_anchor or w["open_a"]
    DocumentSourceLink.objects.create(revision=doc.head, position=1, anchor=anchor, version=anchor.version,
                                      original_quote=QUOTE)
    return doc


def _complete(monkeypatch, adapter, reply):
    seen = []

    def complete(self, profile, system, prompt, *, max_tokens, timeout=None):
        seen.append(prompt)
        return reply

    monkeypatch.setattr(adapter, "complete", complete)
    return seen


def _start(w, capture, body):
    with capture(execute=True):
        return w["client"].post("/api/proceedings/X1/analysis/draft-edits", body, format="json")


def test_edits_are_checked_and_accepting_adds_tracked_changes(w, isolated_vault, monkeypatch, run_sync,
                                                               django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       base_url="http://127.0.0.1:9", model_id="m")
    doc = _word(w)
    seen = _complete(monkeypatch, providers.LocalCompatibleAdapter, json.dumps([
        {"find": "respondent failed to pay", "replace": "respondent did not pay", "reason": "Plainer."},
        {"find": "suspended on 1 May", "replace": "cut off on 1 May", "reason": "A quotation: dropped."},
        {"find": "not in the draft", "replace": "x", "reason": "Dropped."},
        {"find": "invoice.\nWe ask", "replace": "invoice. We ask", "reason": "Two paragraphs: dropped."},
    ]))
    resp = _start(w, django_capture_on_commit_callbacks,
                  {"draft": doc.id, "profile_id": profile.id, "instructions": "Keep it short."})
    assert resp.status_code == 202, resp.content
    assert resp.json()["scope"] == {"kind": "draft_edits", "id": str(doc.id)}
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert (run.status, run.error, run.created_count) == ("done", "", 1)
    assert "The respondent failed to pay the invoice." in seen[0] and "Keep it short." in seen[0]
    p = Proposal.objects.get(kind=Proposal.Kind.DRAFT_EDITS)
    assert p.title == "1 suggested edit to Reply"
    assert p.payload["edits"] == [{"find": "respondent failed to pay", "replace": "respondent did not pay",
                                   "reason": "Plainer."}]

    # Running again does not suggest an edit that is still waiting.
    again = _start(w, django_capture_on_commit_callbacks, {"draft": doc.id, "profile_id": profile.id})
    assert SuggestionRun.objects.get(run_id=again.json()["run_id"]).created_count == 0

    ok = w["client"].post(f"/api/proceedings/X1/ai/proposals/{p.id}/accept", {}, format="json")
    assert ok.status_code == 200, ok.content
    assert ok.json()["created"]["note"] == "Added 1 tracked change to the draft."
    doc.refresh_from_db()
    assert doc.head.number == 2
    assert wordfile.structure(doc.head.blob.path.read_bytes())["comments"] == 1
    assert "did not pay" in doc.head.text and QUOTE in doc.head.text


def test_a_draft_quoting_a_privileged_source_never_goes_to_hosted_ai(w, isolated_vault, monkeypatch, run_sync,
                                                                       django_capture_on_commit_callbacks):
    monkeypatch.setenv("TEST_FAKE_KEY", "fake-key")
    hosted = AiProfile.objects.create(name="Hosted", kind=AiProfile.Kind.ANTHROPIC, destination="hosted_ai",
                                      model_id="m", api_key_env="TEST_FAKE_KEY")
    doc = _word(w, quote_anchor=w["priv_a"])
    seen = _complete(monkeypatch, providers.AnthropicAdapter, "[]")
    resp = _start(w, django_capture_on_commit_callbacks, {"draft": doc.id, "profile_id": hosted.id})
    assert resp.status_code == 403 and "hosted AI" in resp.json()["detail"]
    assert seen == [] and not SuggestionRun.objects.exists()


def test_errors(w, isolated_vault, django_capture_on_commit_callbacks):
    doc = _word(w)
    assert _start(w, django_capture_on_commit_callbacks, {"draft": doc.id}).status_code == 400  # no AI set up
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       base_url="http://127.0.0.1:9", model_id="m")
    note = draft_services.create_document(proceeding=w["x1"], user=w["user"], title="Note", content="Text.",
                                          origin=WorkingDocument.Origin.BLANK)
    not_word = _start(w, django_capture_on_commit_callbacks, {"draft": note.id, "profile_id": profile.id})
    assert not_word.status_code == 400 and "Word" in not_word.json()["detail"]
    assert _start(w, django_capture_on_commit_callbacks, {"draft": 99999, "profile_id": profile.id}).status_code == 404
    other = w["client"].post("/api/proceedings/X2/analysis/draft-edits", {"draft": doc.id, "profile_id": profile.id},
                             format="json")
    assert other.status_code == 404  # the draft belongs to X1


def test_accepting_checks_quotations_again_on_the_draft_as_it_is_now(w, isolated_vault):
    doc = _word(w)
    later = "The respondent failed to pay the invoice."
    p = Proposal.objects.create(
        proceeding=w["x1"], kind=Proposal.Kind.DRAFT_EDITS, title="2 suggested edits to Reply", created_by=w["user"],
        payload={"draft": doc.id, "draft_title": "Reply", "revision": doc.head.number, "edits": [
            {"find": "respondent failed to pay", "replace": "respondent did not pay", "reason": "Plainer."},
            {"find": "ask the court to order", "replace": "ask the court for", "reason": "Shorter."},
        ]},
    )
    # Since the AI read it, the first sentence became a quotation from a source.
    DocumentSourceLink.objects.create(revision=doc.head, position=2, anchor=w["open_a"], version=w["open_a"].version,
                                      original_quote=later)
    ok = w["client"].post(f"/api/proceedings/X1/ai/proposals/{p.id}/accept", {}, format="json")
    assert ok.status_code == 200, ok.content
    created = ok.json()["created"]
    assert created["note"] == ("Added 1 tracked change to the draft; 1 edit inside a quotation from a source was left "
                               "out.")
    assert [s["index"] for s in created["skipped"]] == [0]
    doc.refresh_from_db()
    assert later in doc.head.text and "ask the court for" in doc.head.text


def test_waived_draft_cannot_send_ungranted_source(w, isolated_vault, django_capture_on_commit_callbacks):
    from caseorg_core.documents.models import UseGrant

    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="m")
    doc = _word(w)
    UseGrant.objects.filter(acquisition__evidence_item=w["open_a"].version.evidence_item).update(status="revoked")
    resp = w["client"].post(f"/api/proceedings/X1/drafts/{doc.id}/approvals",
                            {"destination": "local_ai", "reason": "Synthetic review"}, format="json")
    assert resp.status_code == 201
    assert _start(w, django_capture_on_commit_callbacks, {"draft": doc.id, "profile_id": profile.id}).status_code == 403


def test_draft_with_excluded_chat_messages_stays_private(w, isolated_vault, monkeypatch):
    from caseorg_core.chats.services import case_scope
    from caseorg_core.documents.models import DocumentVersion
    from .services import suggest_edits

    doc = _word(w)
    versions = DocumentVersion.objects.filter(pk=w["open_a"].version_id)
    versions.update(kind=DocumentVersion.Kind.CHAT)
    monkeypatch.setattr(case_scope, "out_messages", lambda case, version_ids: versions.filter(pk__in=version_ids))
    assert not suggest_edits._permitted(w["user"], w["x1"], doc, "local_ai")


def test_cut_draft_does_not_accept_edits_to_unread_text(w, isolated_vault, monkeypatch, run_sync,
                                                        django_capture_on_commit_callbacks):
    from .services import suggest_edits

    doc = _word(w)
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="m")
    monkeypatch.setattr(suggest_edits, "MAX_TEXT_CHARS", 45)
    _complete(monkeypatch, providers.LocalCompatibleAdapter,
              json.dumps([{"find": "We ask the court", "replace": "We request"}]))
    response = _start(w, django_capture_on_commit_callbacks, {"draft": doc.id, "profile_id": profile.id})
    run = SuggestionRun.objects.get(run_id=response.json()["run_id"])
    assert run.status == "done" and run.created_count == 0
    assert suggestion_runs.run_payload(run)["scope"]["partial"]


def test_accept_cannot_override_the_revision_the_model_read(w, isolated_vault):
    doc = _word(w)
    payload = {"draft": doc.id, "revision": doc.head.number + 1,
               "edits": [{"find": "ask the court to order", "replace": "ask the court for"}]}
    proposal = Proposal.objects.create(proceeding=w["x1"], created_by=w["user"],
                                       kind=Proposal.Kind.DRAFT_EDITS, title="Stale edits", payload=payload)
    url = f"/api/proceedings/X1/ai/proposals/{proposal.pk}/accept"
    response = w["client"].post(url, {"payload": {**payload, "revision": doc.head.number}}, format="json")
    assert response.status_code == 409
    proposal.refresh_from_db()
    assert proposal.status == "pending"


def test_revoked_draft_source_hides_edits_in_all_review_responses(w, isolated_vault):
    from caseorg_core.documents.models import UseGrant

    doc = _word(w)
    p = Proposal.objects.create(
        proceeding=w["x1"], created_by=w["user"], kind=Proposal.Kind.DRAFT_EDITS, title="Synthetic secret title",
        payload={"draft": doc.pk, "revision": doc.head.number,
                 "edits": [{"find": "Synthetic secret text", "replace": "Shorter"}]},
    )
    client = w["client"]
    root = "/api/proceedings/X1/"
    url = f"{root}ai/proposals/{p.pk}"
    assert client.get(url).json()["payload"] == p.payload
    UseGrant.objects.filter(acquisition__evidence_item=w["open_a"].version.evidence_item).update(status="revoked")
    assert client.get(url).json()["accept_blocked"]
    assert client.post(url + "/accept", {}, format="json").status_code == 403
    for response in (client.get(url), client.get(root + "ai/proposals"), client.get(root + "inbox/suggestions"),
                     client.post(url + "/reject", {}, format="json")):
        assert response.status_code == 200
        assert "Synthetic secret" not in str(response.json())


def test_stale_edits_warn_before_accept_and_do_not_suppress_new_review(w, isolated_vault):
    from .services import suggest_edits

    doc = _word(w)
    proposal = Proposal.objects.create(
        proceeding=w["x1"], created_by=w["user"], kind=Proposal.Kind.DRAFT_EDITS, title="Earlier revision",
        payload={"draft": doc.pk, "revision": doc.head.number,
                 "edits": [{"find": "ask the court to order", "replace": "ask the court for"}]},
    )
    url = f"/api/proceedings/X1/ai/proposals/{proposal.pk}"
    assert not w["client"].get(url).json()["accept_blocked"]
    assert suggest_edits._waiting(w["x1"], doc)
    draft_services.save_docx(document_id=doc.pk, user=w["user"], data=doc.head.blob.path.read_bytes(),
                             parent_number=doc.head.number, idempotency_key="next-revision", title="Revision two")
    doc.refresh_from_db()
    assert not suggest_edits._waiting(w["x1"], doc)
    assert "draft changed" in w["client"].get(url).json()["accept_blocked"]
    assert w["client"].post(url + "/accept", {}, format="json").status_code == 409


def test_local_structured_edits_leave_the_draft_unchanged(w, isolated_vault, monkeypatch, run_sync,
                                                         django_capture_on_commit_callbacks):
    profile = AiProfile.objects.create(name="Local", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       model_id="qwen3.5:4b-q4_K_M")
    doc = _word(w)

    def complete(self, profile, system, prompt, **options):
        schema = options["json_schema"]
        assert schema["maxItems"] == 5 and schema["items"]["required"] == ["find", "replace", "reason"]
        return json.dumps([{"find": "failed to pay", "replace": "did not pay", "reason": "Plain language."}])

    monkeypatch.setattr(providers.LocalCompatibleAdapter, "complete", complete)
    resp = _start(w, django_capture_on_commit_callbacks, {"draft": doc.id, "profile_id": profile.id})
    run = SuggestionRun.objects.get(run_id=resp.json()["run_id"])
    assert (run.status, run.created_count) == ("done", 1), run.error
    doc.refresh_from_db()
    assert doc.head.number == 1 and "failed to pay" in doc.head.text
