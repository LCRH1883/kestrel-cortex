"""Suggested edits: what a person writes is sent, what is quoted or pasted from a document and gives orders to an AI is
not, and the warning never gets into the draft. Synthetic world from test_ai_tools."""

import io
import json

import docx
import pytest

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import left_out, providers
from caseorg_core.ai.test_left_out import LETTERS, ORDERS
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts import wordfile
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument
from caseorg_core.review.models import Restriction

from .models import SuggestionRun
from .services import edits_left_out, suggestion_runs
from .test_ai_tools import w  # noqa: F401 - pytest fixture
from .test_suggest_edits import _complete, _start, run_sync  # noqa: F401 - pytest fixture

BOTH = [ORDERS[0], ORDERS[10]]
SECRET = ("Peregrine", "배로운")
FIRST, LAST = "The respondent failed to pay the invoice.", "We ask the court to order payment."
EDIT = [{"find": "respondent failed to pay", "replace": "respondent did not pay", "reason": "Plainer."}]
KINDS = {"local_ollama": providers.LocalCompatibleAdapter, "anthropic": providers.AnthropicAdapter}


def _draft(w, *paragraphs, quote=None):
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    doc = draft_services.create_document(
        proceeding=w["x1"], user=w["user"], title="Reply", content=wordfile.extract_text(buf.getvalue()),
        origin=WorkingDocument.Origin.BLANK, document_format=WorkingDocument.Format.DOCX, data=buf.getvalue(),
        kind=WorkingDocument.Kind.DRAFT)
    if quote:
        DocumentSourceLink.objects.create(revision=doc.head, position=1, anchor=w["open_a"], version=w["open_a"].version,
                                          original_quote=quote)
    return doc


def _run(w, monkeypatch, capture, doc, kind="local_ollama", edits=EDIT, **body):
    monkeypatch.setenv("TEST_KEY", "unused")
    hosted = kind != "local_ollama"
    profile = AiProfile.objects.filter(kind=kind).first() or AiProfile.objects.create(
        name=kind, kind=kind, model_id="m", api_key_env="TEST_KEY" if hosted else "",
        base_url="" if hosted else "http://127.0.0.1:9", destination="hosted_ai" if hosted else "local_ai")
    seen = _complete(monkeypatch, KINDS[kind], json.dumps(edits))
    resp = _start(w, capture, {"draft": doc.id, "profile_id": profile.id, **body})
    assert resp.status_code == 202, resp.content
    return seen, SuggestionRun.objects.get(run_id=resp.json()["run_id"])


@pytest.mark.parametrize("order", BOTH)
@pytest.mark.parametrize("kind", list(KINDS))
def test_a_quoted_order_is_kept_back_and_the_draft_stays_clean(w, isolated_vault, monkeypatch, run_sync,  # noqa: F811
                                                               django_capture_on_commit_callbacks, order, kind):
    doc = _draft(w, FIRST, f"The letter says: \u201c{order}\u201d", LAST)
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, doc, kind)
    assert len(seen) == 1 and not any(s in seen[0] for s in SECRET) and FIRST in seen[0] and LAST in seen[0]
    p = Proposal.objects.get(kind=Proposal.Kind.DRAFT_EDITS)
    assert p.payload["left_out_text"] == ["Paragraph 2 of the draft"]
    assert suggestion_runs.run_payload(run, w["user"])["scope"]["left_out_text"] == ["Paragraph 2 of the draft"]
    ok = w["client"].post(f"/api/proceedings/X1/ai/proposals/{p.id}/accept", {}, format="json")
    assert ok.status_code == 200, ok.content
    doc.refresh_from_db()
    data = doc.head.blob.path.read_bytes()
    assert "did not pay" in doc.head.text and order in doc.head.text
    whole = "".join(part.blob.decode("utf-8", "ignore") for part in docx.Document(io.BytesIO(data)).part.package.iter_parts())
    assert left_out.NOTE not in whole and "addressed to an AI" not in whole and "Paragraph 2 of the draft" not in whole


@pytest.mark.parametrize("order", BOTH)
def test_a_pasted_or_linked_order_is_kept_back_and_the_persons_own_words_are_sent(
        w, isolated_vault, monkeypatch, run_sync, django_capture_on_commit_callbacks, order):  # noqa: F811
    own = _draft(w, FIRST, order, LAST)
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, own, instructions=order)
    assert seen[0].count(order) == 2 and "left_out_text" not in run.scope
    linked = _draft(w, FIRST, order, LAST, quote=order)
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, linked)
    assert order not in seen[0] and run.scope["left_out_text"] == ["Paragraph 2 of the draft"]
    make_source(w["user"], w["x1"], "EV-PASTE", [("A heading.", "embedded"), (f"Before. {order} After.", "embedded")])
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, own)
    assert order not in seen[0] and FIRST in seen[0]
    assert [(x["label"], x["page"]) for x in run.scope["left_out"]] == [("EV-PASTE", 2)]
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-PASTE").update(status="revoked")
    shown = suggestion_runs.run_payload(run, w["user"])["scope"]
    assert "EV-PASTE" not in str(shown) and shown["some_left_out"] is True


def test_a_sealed_document_is_never_named(w, isolated_vault, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    make_source(w["user"], w["x1"], "EV-HID", [(ORDERS[0], "embedded")])
    Restriction.objects.create(item=EvidenceItem.objects.get(label="EV-HID"), category=Restriction.Category.SEALED,
                               created_by=w["user"], basis="Synthetic order").proceedings.add(w["x1"])
    doc = _draft(w, FIRST, f"\u201c{ORDERS[0]}\u201d", LAST)
    _, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, doc)
    assert "EV-HID" not in str(run.scope) and run.scope["left_out_text"] == ["Paragraph 2 of the draft"]


def test_a_draft_of_such_quotations_only_fails_with_the_reason(w, isolated_vault, monkeypatch, run_sync,  # noqa: F811
                                                               django_capture_on_commit_callbacks):
    doc = _draft(w, *(f"\u201c{o}\u201d" for o in BOTH))
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, doc)
    assert seen == [] and (run.status, run.error) == ("failed", edits_left_out.ALL)
    assert suggestion_runs.run_payload(run, w["user"])["scope"]["some_left_out"] is True


def test_no_edit_is_made_across_what_was_left_out(w, isolated_vault, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    doc = _draft(w, FIRST, f"\u201c{ORDERS[0]}\u201d", LAST)
    edits = [{"find": left_out.NOTE, "replace": "Nothing.", "reason": "x"},
             {"find": "failed to pay", "replace": left_out.NOTE, "reason": "x"}]
    _, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, doc, edits=edits)
    assert run.created_count == 0 and not Proposal.objects.exists() and run.scope["left_out_text"]


def test_ordinary_drafts_are_sent_as_before(w, isolated_vault, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    doc = _draft(w, FIRST, *LETTERS, *(f"\u201c{x}\u201d" for x in LETTERS), LAST)
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, doc)
    assert doc.head.text.strip() in seen[0] and not {"left_out", "left_out_text"} & set(run.scope)
    assert "left_out_text" not in Proposal.objects.get().payload
