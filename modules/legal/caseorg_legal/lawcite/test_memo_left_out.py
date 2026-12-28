"""Research memo: what gives orders to an AI is not sent, and the warning stands beside the memo, never in it."""

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import left_out, providers
from caseorg_core.ai.test_left_out import LETTERS, ORDERS
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review.models import Restriction
from caseorg_legal.authorities.models import AuthorityPinpoint
from caseorg_legal.legislation.models import SectionUse

from . import memo, memo_left_out
from .models import ResearchMemoRun
from .test_memo import _fake_complete, _memo, _profile, _start, case, client, hosted, no_real_network, user  # noqa: F401

BOTH = [ORDERS[0], ORDERS[10]]
SECRET = ("Peregrine", "배로운")
RUNS = "/api/proceedings/C1/research-memo-runs"


def _run(client, monkeypatch, capture, adapter, reply):  # noqa: F811
    sent = []
    _fake_complete(monkeypatch, adapter, reply, sent)
    monkeypatch.setattr(memo, "enqueue", memo.execute)
    resp = _start(client, capture)
    assert resp.status_code == 202, resp.content
    return sent, client.get(f"{RUNS}/{resp.json()['id']}").json()


def _anchor(pin, text):
    Anchor.objects.filter(pk=pin.anchor_id).update(quote=text)


@pytest.mark.parametrize("order", BOTH)
def test_every_text_of_the_material_is_guarded(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks, order):  # noqa: F811
    _anchor(case.p93, order)
    AuthorityPinpoint.objects.filter(pk=case.p65.pk).update(quote=order)
    AuthorityPinpoint.objects.filter(pk=case.padv.pk).update(proposition=order)
    case.claim.title = order
    case.claim.save()
    case.element.description = order
    case.element.save()
    case.ours.text = f"The renewal was late. {order}"
    case.ours.save()
    SectionUse.objects.filter(section=case.s5).update(text_snapshot=order)
    sent, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, _memo(case))
    assert len(sent) == 1 and not any(s in str(sent) for s in SECRET)
    assert "The renewal was late." in sent[0]["prompt"] and memo_left_out.ASK in sent[0]["system"]
    assert run["status"] == "done", run
    assert [x["label"] for x in run["left_out"]] == ["EV-MEMO-O"] and run["some_left_out"] is True
    assert set(memo_left_out.PARTS.values()) <= {*run["left_out_text"]} and "A quotation saved with an authority" in run["left_out_text"]
    # Never in the draft itself.
    doc = WorkingDocument.objects.get(pk=run["document"]["id"])
    assert "addressed to an AI" not in f"{doc.title}{doc.head.text}"
    assert not any(s in doc.head.text for s in SECRET)
    listed = client.get(RUNS, {"document": doc.pk}).json()["results"]
    assert [r["id"] for r in listed] == [run["id"]] and listed[0]["left_out"] == run["left_out"]
    assert client.get(RUNS, {"document": doc.pk + 999}).json()["results"] == []


def test_a_note_repeated_by_the_ai_does_not_reach_the_draft(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    _anchor(case.p93, ORDERS[0])
    _, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter,
                  f"{_memo(case)}\n{left_out.NOTE}\n")
    assert left_out.NOTE not in WorkingDocument.objects.get(pk=run["document"]["id"]).head.text


def test_a_failed_run_still_says_what_was_left_out(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    _anchor(case.p93, ORDERS[0])
    _, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, "")
    assert run["status"] == "failed" and run["document"] is None and [x["label"] for x in run["left_out"]] == ["EV-MEMO-O"]


def test_the_note_names_only_what_the_run_and_the_person_may_see(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    _anchor(case.psecret, ORDERS[0])  # not for court
    sent, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, _memo(case))
    assert "left_out" not in run and "some_left_out" not in run and memo_left_out.ASK not in sent[0]["system"]
    AiProfile.objects.update(is_default=False)
    _profile(AiProfile.Kind.LOCAL_OLLAMA)
    sent, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.LocalCompatibleAdapter, _memo(case))
    assert [x["label"] for x in run["left_out"]] == ["EV-MEMO-P"] and "Peregrine" not in str(sent)
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-MEMO-P").update(status="revoked")
    shown = client.get(f"{RUNS}/{run['id']}").json()
    assert shown["left_out"] == [] and shown["some_left_out"] is True and "EV-MEMO-P" not in str(shown)


def test_a_sealed_source_is_neither_sent_nor_named(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    _anchor(case.p93, ORDERS[0])
    Restriction.objects.create(item=EvidenceItem.objects.get(label="EV-MEMO-O"), category=Restriction.Category.SEALED,
                               created_by=case.user, basis="Synthetic order").proceedings.add(case.c1)
    sent, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, _memo(case))
    assert "Peregrine" not in str(sent) and "EV-MEMO-O" not in str(run)


def test_ordinary_material_is_sent_as_before(case, client, hosted, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    _anchor(case.p93, LETTERS[3])
    case.ours.text = "\n".join(LETTERS)
    case.ours.save()
    sent, run = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, _memo(case))
    assert not {"left_out", "left_out_text", "some_left_out"} & set(run)
    assert not {"left_out", "left_out_text"} & set(ResearchMemoRun.objects.get(pk=run["id"]).source_counts)
    monkeypatch.setattr(left_out, "spans", lambda text: [])
    again, _ = _run(client, monkeypatch, django_capture_on_commit_callbacks, providers.AnthropicAdapter, _memo(case))
    assert sent == again
