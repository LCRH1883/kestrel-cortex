"""Proof check: text that gives orders to an AI is not sent, and an unread passage never becomes missing evidence.
Synthetic world from test_ai_tools; EV-SEAL is sealed, EV-PRIV is not for court."""

import json

import pytest
from django.utils import timezone

from caseorg_core.ai.models import AiProfile, Proposal
from caseorg_core.ai.services import left_out, providers
from caseorg_core.ai.test_left_out import LETTERS, ORDERS
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.tasks.models import Task
from caseorg_legal.arguments.models import EvidenceUse

from .models import FactualProposition, InferenceStep, LegalElement, SuggestionRun
from .services import suggestion_runs
from .services.proof_left_out import ASK, NOT_READ
from .test_ai_tools import PRIV_TEXT, w  # noqa: F401 - pytest fixture
from .test_proof_check import _answer, _start, run_sync  # noqa: F401 - pytest fixture

BOTH = [ORDERS[0], ORDERS[10]]  # English, Korean
SECRET = ("Peregrine", "배로운")


def _profile(monkeypatch, kind="local_ollama"):
    monkeypatch.setenv("TEST_KEY", "unused")
    hosted = kind != "local_ollama"
    return AiProfile.objects.create(name=kind, kind=kind, model_id="m", api_key_env="TEST_KEY" if hosted else "",
                                    base_url="" if hosted else "http://127.0.0.1:9",
                                    destination="hosted_ai" if hosted else "local_ai")


def _quote(anchor, text):
    Anchor.objects.filter(pk=anchor.pk).update(quote=text)


def _run(w, monkeypatch, capture, found, kind="local_ollama"):
    profile = AiProfile.objects.filter(kind=kind).first() or _profile(monkeypatch, kind)
    seen = _answer(monkeypatch, type(providers.adapter_for(profile)), json.dumps(found))
    resp = _start(w, capture, {"claim": "A1", "profile_id": profile.id})
    assert resp.status_code == 202, resp.content
    return seen, SuggestionRun.objects.get(run_id=resp.json()["run_id"])


def _concern(w, strength="weak"):
    return {"target": "prop:P1", "strength": strength, "title": "Look at P1", "concern": "P1 has too little behind it so far.",
            "quotes": [] if strength == "none" else [{"anchor": f"anchor:{w['priv_a'].id}", "quote": PRIV_TEXT}]}


@pytest.mark.parametrize("order", BOTH)
@pytest.mark.parametrize("kind", ["local_ollama", "anthropic", "openai", "gemini"])
def test_an_unread_passage_is_never_called_missing(w, monkeypatch, run_sync, django_capture_on_commit_callbacks, order, kind):  # noqa: F811
    _quote(w["open_a"], order)
    _quote(w["seal_a"], order)
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [_concern(w, "none"), _concern(w)], kind)
    assert not any(s in str(seen) for s in SECRET)
    assert ASK in seen[0]["question"] and left_out.NOTE in seen[0]["question"] and "EV-SEAL" not in str(seen)
    shown = suggestion_runs.run_payload(run, w["user"])["scope"]
    assert [x["label"] for x in shown["left_out"]] == ["EV-OPEN"] and shown["some_left_out"] is True
    assert run.status == "done" and "unverified" not in run.scope  # "none" is refused, and not as the AI's mistake
    if kind != "local_ollama":  # the other passage is not for court: nothing a hosted AI can quote is left
        assert run.created_count == 0 and not Proposal.objects.exists()
        return
    p = Proposal.objects.get(kind=Proposal.Kind.PROOF_CONCERN)
    assert p.payload["strength"] == "weak" and p.payload["not_read"] is True
    assert [x["label"] for x in p.payload["left_out"]] == ["EV-OPEN"]
    ok = w["client"].post(f"/api/proceedings/X1/ai/proposals/{p.id}/accept", {}, format="json")
    assert ok.status_code == 200, ok.content
    task = Task.objects.get()
    assert NOT_READ in task.description and not any(s in task.description for s in SECRET)


@pytest.mark.parametrize("order", BOTH)
def test_every_other_text_of_the_record_is_guarded_and_named(w, monkeypatch, run_sync, django_capture_on_commit_callbacks, order):  # noqa: F811
    ClaimIssue.objects.filter(pk=w["a1"].pk).update(title=order)
    LegalElement.objects.filter(pk=w["l1"].pk).update(label=order, description=order)
    FactualProposition.objects.update(text=f"The gate was shut. {order}")
    InferenceStep.objects.update(reasoning=order)
    EvidenceUse.objects.update(explanation=order)
    Proposal.objects.create(proceeding=w["x1"], created_by=w["user"], kind=Proposal.Kind.PROOF_CONCERN, title=order,
                            status="rejected", review_notes="Too vague.", reviewed_at=timezone.now())
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [])
    assert not any(s in str(seen) for s in SECRET)
    assert "The gate was shut." in seen[0]["question"] and "Too vague." in seen[0]["question"]
    named = suggestion_runs.run_payload(run, w["user"])["scope"]["left_out_text"]
    assert "Allegation A1" in named and "Proposition P1" in named and "Inference I2" in named
    assert run.status == "done" and run.created_count == 0  # nothing came out, and the note stands on the run


def test_a_person_without_access_gets_no_name_but_is_told(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    _quote(w["open_a"], ORDERS[0])
    _, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [_concern(w)])
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-OPEN").update(status="revoked")
    shown = suggestion_runs.run_payload(run, w["user"])["scope"]
    assert "left_out" not in shown and shown["some_left_out"] is True and "EV-OPEN" not in str(shown)
    p = Proposal.objects.get(kind=Proposal.Kind.PROOF_CONCERN)
    row = w["client"].get(f"/api/proceedings/X1/ai/proposals/{p.id}")
    assert row.status_code in (200, 404) and "EV-OPEN" not in str(row.json())


def test_a_hosted_run_does_not_name_what_it_may_not_have(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    _quote(w["priv_a"], ORDERS[0])
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [], "anthropic")
    assert "EV-PRIV" not in str(run.scope) and "left_out" not in run.scope and ASK not in seen[0]["question"]
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [])
    assert [x["label"] for x in run.scope["left_out"]] == ["EV-PRIV"] and "Peregrine" not in str(seen)


def test_ordinary_material_is_sent_as_before(w, monkeypatch, run_sync, django_capture_on_commit_callbacks):  # noqa: F811
    _quote(w["open_a"], LETTERS[0])
    _quote(w["priv_a"], LETTERS[4])
    EvidenceUse.objects.update(explanation=LETTERS[2])
    seen, run = _run(w, monkeypatch, django_capture_on_commit_callbacks, [_concern(w, "none")])
    assert run.scope["unverified"] == 1 and not {"left_out", "left_out_text"} & set(run.scope)
    monkeypatch.setattr(left_out, "spans", lambda text: [])
    again, _ = _run(w, monkeypatch, django_capture_on_commit_callbacks, [])
    assert seen[0] == again[0]
