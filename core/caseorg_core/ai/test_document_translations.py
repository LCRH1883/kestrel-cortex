"""An agent's translation is only suggested; accepted, it is shown beside the document it belongs to. Synthetic."""

import pytest

from caseorg_core.ai.models import DocumentTranslation, Proposal
from caseorg_core.ai.services import document_translations, tools
from caseorg_core.citations.testing import make_source
from caseorg_core.documents import purge
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction
from caseorg_core.sync import hooks
from caseorg_core.sync.export_scope import ExportScope

from .test_cf7_review_tray import ai_world  # noqa: F401

KOREAN = "승인 요청이 아직 보류 중입니다."


@pytest.fixture
def desk(ai_world):  # noqa: F811
    make_source(ai_world["user"], ai_world["C1"], "EV-9503", [("Page one text.", "embedded"),
                                                              ("Page two text.", "embedded")])
    return ai_world


def call(desk, args, destination=policy.HOSTED_AI):
    return tools.dispatch_tool("propose_translation", args, user=desk["user"], proceeding=desk["C1"],
                               destination=destination, provider_name="Agent", model_id="model-x")


def ask(desk, **over):
    made = call(desk, {"label": "EV-9503", "page": 2, "language": "ko", "text": KOREAN, **over})
    assert made.get("status") == "pending", made
    return made["proposal_id"]


def url(pk):
    return f"/api/proceedings/C1/ai/proposals/{pk}"


def shown(desk, label="EV-9503"):
    resp = desk["client"].get(f"/api/proceedings/C1/ai/translations/{label}?version=1")
    assert resp.status_code == 200, resp.content
    return resp.json()["translations"]


def test_a_suggestion_keeps_its_text_out_of_the_proposal_and_shows_nowhere_yet(desk):
    pk = ask(desk)
    proposal = Proposal.objects.get(pk=pk)
    assert set(proposal.payload) == {"version_uuid", "page", "language"}
    assert KOREAN not in f"{proposal.title}{proposal.payload}{proposal.citations}"
    view = desk["client"].get(url(pk)).json()
    assert view["accept_blocked"] == "" and view["payload"] == {
        "page": 2, "language": "ko", "label": "EV-9503", "document": "EV-9503 (test)", "version": 1, "text": KOREAN}
    assert shown(desk) == []


def test_accepting_shows_it_with_the_document(desk):
    pk = ask(desk)
    view = desk["client"].get(url(pk)).json()
    resp = desk["client"].post(f"{url(pk)}/accept", {"title": view["title"], "payload": view["payload"]}, format="json")
    assert resp.status_code == 200, resp.content
    row, = shown(desk)
    assert (row["page"], row["language"], row["text"], row["edited"]) == (2, "ko", KOREAN, False)
    assert row["model_id"] == "model-x" and row["accepted_by"] == desk["user"].username
    after = desk["client"].get(url(pk)).json()
    assert after["created_object_type"] == "ai.DocumentTranslation"
    assert after["created_summary"] == {"label": "EV-9503", "version": 1, "page": 2}


def test_an_edit_keeps_the_ai_wording_and_cannot_move_the_translation(desk):
    pk = ask(desk)
    resp = desk["client"].post(f"{url(pk)}/accept", {"payload": {
        "text": "Corrected wording", "page": 1, "language": "fr", "version_uuid": "x"}}, format="json")
    assert resp.status_code == 200, resp.content
    row, = shown(desk)
    assert (row["page"], row["language"], row["text"], row["edited"]) == (2, "ko", "Corrected wording", True)
    assert set(DocumentTranslation.objects.values_list("text", "edited")) == {
        (KOREAN, False), ("Corrected wording", True)}
    assert desk["client"].get(url(pk)).json()["payload"]["text"] == "Corrected wording"


def test_an_empty_edit_is_refused_and_a_rejected_one_is_never_shown(desk):
    pk = ask(desk)
    assert desk["client"].post(f"{url(pk)}/accept", {"payload": {"text": " "}}, format="json").status_code == 400
    assert Proposal.objects.get(pk=pk).status == "pending"
    assert desk["client"].post(f"{url(pk)}/reject", {}, format="json").status_code == 200
    assert shown(desk) == []


def test_the_last_one_accepted_is_shown_for_each_page_and_language(desk):
    asked = [ask(desk, text="first"), ask(desk, text="second"), ask(desk, text="other", language="fr"),
             ask(desk, text="whole", page=None)]
    for pk in asked:
        assert desk["client"].post(f"{url(pk)}/accept", {}, format="json").status_code == 200
    assert [(r["page"], r["language"], r["text"]) for r in shown(desk)] == [
        (None, "ko", "whole"), (2, "fr", "other"), (2, "ko", "second")]


@pytest.mark.parametrize("args", [
    {"label": "NO-SUCH"}, {"version": 9}, {"page": 7}, {"page": "2"}, {"language": "Korean language"}, {"text": "  "},
    {"text": "x" * (document_translations.MAX_CHARS + 1)}, {"label": "EV-9502", "page": 1},
])
def test_what_cannot_be_suggested(desk, args):
    """Including a document marked not for court, which a hosted agent may not read."""
    made = call(desk, {"label": "EV-9503", "page": 2, "language": "ko", "text": KOREAN, **args})
    assert "error" in made
    assert not Proposal.objects.exists() and not DocumentTranslation.objects.exists()


def test_a_chat_is_left_to_its_own_translations(desk):
    DocumentVersion.objects.filter(evidence_item__label="EV-9503").update(kind=DocumentVersion.Kind.CHAT)
    assert "Translation tab" in call(desk, {"label": "EV-9503", "language": "ko", "text": KOREAN})["error"]


def test_sealing_the_document_hides_its_translation_and_holds_it_back_from_sync(desk):
    accepted, waiting = ask(desk), ask(desk)
    assert desk["client"].post(f"{url(accepted)}/accept", {}, format="json").status_code == 200
    pks = set(DocumentTranslation.objects.values_list("pk", flat=True))
    assert ExportScope(desk["user"]).allowed(DocumentTranslation, pks) == pks
    Restriction.objects.create(item=EvidenceItem.objects.get(label="EV-9503"), created_by=desk["user"],
                               category=Restriction.Category.SEALED, basis="Synthetic")
    assert desk["client"].get("/api/proceedings/C1/ai/translations/EV-9503").status_code == 404
    assert ExportScope(desk["user"]).allowed(DocumentTranslation, pks) == set()
    for pk in (accepted, waiting):
        assert KOREAN not in desk["client"].get(url(pk)).content.decode()
    assert desk["client"].post(f"{url(waiting)}/accept", {}, format="json").status_code == 403


def test_erasing_the_document_erases_the_text(desk):
    pk = ask(desk)
    planned = purge.plan(EvidenceItem, [EvidenceItem.objects.get(label="EV-9503").pk])
    assert ("delete", DocumentTranslation, [DocumentTranslation.objects.get().pk]) in planned.ops
    DocumentTranslation.objects.all()._raw_delete("default")
    assert KOREAN not in str(Proposal.objects.filter(pk=pk).values())
    view = desk["client"].get(url(pk)).json()
    assert view["accept_blocked"] == document_translations.NOT_HERE
    assert desk["client"].post(f"{url(pk)}/reject", {}, format="json").status_code == 200


def test_an_older_copy_is_not_sent_either_row():
    caps = set(hooks.capabilities())
    for change in ({"model": "ai.DocumentTranslation"}, {"model": "ai.Proposal", "fields": {"kind": "translation"}}):
        assert hooks.supports_batch([change], caps)
        assert not hooks.supports_batch([change], caps - {document_translations.CAPABILITY})
