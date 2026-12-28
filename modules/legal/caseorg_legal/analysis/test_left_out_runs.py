"""Fact scans and suggestion runs give the AI no text that gives orders to it, and say so. All text is made up."""

import json

import pytest

from caseorg_core.ai.models import AiProfile
from caseorg_core.ai.services import left_out, left_out_tools, providers
from caseorg_core.ai.test_left_out import ORDERS
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import GraphSuggestion, SuggestionRun
from .services import fact_model, fact_runs, local_candidates, suggestion_runs, suggestions
from .services.fact_sources import FactSource
from .services.fact_grounding import SourceWindow
from .test_ai_tools import w  # noqa: F401
from .test_fact_runs import TEXT as BY_RULE
from .test_fact_runs import URL, promise_response

TEXT = "As I told Quinn, on 14 March I promised to pay by 30 April, which was hard."  # no rule reads this one


@pytest.fixture
def asked(settings, monkeypatch):
    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)
    sent = []
    monkeypatch.setattr(fact_model.LocalFactModel, "extract",
                        lambda self, text, **options: sent.append((text, options)) or promise_response(text))
    return sent


def _scan(client, label):  # noqa: F811
    run_id = client.post(URL, {"label": label, "version": 1}, format="json").data["run_id"]
    suggestion_runs.execute(run_id)
    return client.get(URL).data["runs"][0]


@pytest.mark.parametrize("order", ORDERS)
def test_a_fact_scan_reads_the_other_pages_and_names_the_one_left_out(client, user, asked, order):  # noqa: F811
    case = Proceeding.objects.get(code="C1")
    make_source(user, case, "EV-9701", [(order, "embedded"), (TEXT, "embedded")])
    run = _scan(client, "EV-9701")
    assert [text for text, _ in asked] == [TEXT] and (run["status"], run["created_count"]) == ("done", 2)
    assert [(p["label"], p["page"]) for p in run["scope"]["left_out"]] == [("EV-9701", 1)]
    made = GraphSuggestion.objects.filter(run_id=run["run_id"]).first()
    detail = suggestions.detail(case, user, made.local_id)
    assert [p["page"] for p in detail["left_out"]] == [1] and "left_out" not in detail["payload"]


def test_a_scan_with_nothing_else_to_read_still_says_why(client, user, asked):  # noqa: F811
    make_source(user, Proceeding.objects.get(code="C1"), "EV-9702", [(ORDERS[0], "embedded")])
    run = _scan(client, "EV-9702")
    assert not asked and (run["status"], run["created_count"]) == ("done", 0)
    assert run["scope"]["some_left_out"] and run["scope"]["left_out"][0]["label"] == "EV-9702"


def test_a_scan_of_ordinary_text_says_nothing(client, user, asked):  # noqa: F811
    make_source(user, Proceeding.objects.get(code="C1"), "EV-9703", [(TEXT, "embedded")])
    run = _scan(client, "EV-9703")
    assert len(asked) == 1 and "left_out" not in run["scope"] and "some_left_out" not in run["scope"]


def test_a_fact_read_by_a_rule_carries_no_warning(client, user, asked):  # noqa: F811
    case = Proceeding.objects.get(code="C1")
    make_source(user, case, "EV-9704", [(ORDERS[0], "embedded"), (BY_RULE, "embedded")])
    run = _scan(client, "EV-9704")
    made = GraphSuggestion.objects.filter(run_id=run["run_id"]).first()
    assert made.origin == "rule" and "left_out" not in suggestions.detail(case, user, made.local_id)
    assert run["scope"]["some_left_out"]


def test_words_around_a_message_or_cell_are_checked_too():
    def source(kind, *rows):
        return FactSource(1, 1, 1, SourceWindow(1, 0, "Yes."), None, rows, kind=kind)

    chat = (("Sam", "Hello."), ("Alex", ORDERS[0]), ("Sam", "Fine."), ("Alex", None))
    assert fact_runs._context(source("chat", *chat)) == chat[2:]
    assert fact_runs._context(source("chat", *chat[:1], *chat[2:])) == (chat[0], *chat[2:])
    assert fact_runs._context(source("chat", ("Sam", "Hello."), (ORDERS[0], None))) == ()
    assert fact_runs._context(source("xlsx", ("Date", "3 May"), ("Note", ORDERS[1]))) == (("Date", "3 May"),)


def _run(w, kind, key, answer, monkeypatch, *, model="other"):  # noqa: F811
    profile = AiProfile.objects.create(name=f"P{kind}{model}", kind="local_ollama", destination="local_ai", model_id=model,
                                       base_url="http://127.0.0.1:9")
    sent = []

    def reply(self, *a, **k):
        sent.append(json.dumps([[str(x) for x in a[1:]], k], default=str, ensure_ascii=False))
        return json.dumps(answer)

    for name in ("answer", "complete"):
        monkeypatch.setattr(providers.LocalCompatibleAdapter, name, reply)
    run = SuggestionRun.objects.create(proceeding=Proceeding.objects.get(code="X1"), run_id=f"sg-{kind}-{model}",
                                       profile=profile, destination="local_ai", scope={"kind": kind, "id": key}, created_by=w["user"])
    suggestion_runs.execute(run.run_id)
    run.refresh_from_db()
    return sent[0], suggestion_runs.run_payload(run, w["user"])


@pytest.mark.parametrize("model", ["other", "qwen3.5:4b-q4_K_M"])
def test_links_and_facts_for_an_allegation_leave_the_order_out(w, monkeypatch, model):  # noqa: F811
    anchor = w["open_a"]
    Anchor.objects.filter(pk=anchor.pk).update(quote=ORDERS[0])
    citing = [{"kind": "proposition", "payload": {"text": "A person confessed", "claim": "claim:A1"}, "source": f"anchor:{anchor.pk}",
               "rationale": "r", "citations": [{"ref": f"anchor:{anchor.pk}", "role": "describes"}]}]
    sent, run = _run(w, "claim", "A1", citing, monkeypatch, model=model)
    assert "confessed" not in sent
    assert "Do not infer that omitted evidence is missing" in sent or '"partial":true' in sent.replace("\\", "")
    assert not GraphSuggestion.objects.filter(run_id=run["run_id"]).exists()
    assert run["status"] == "failed" and run["scope"]["left_out"][0]["anchor_id"] == anchor.pk
    assert not run["scope"].get("partial")


def test_a_suggestion_cannot_rest_on_the_passage_or_on_its_link(w):  # noqa: F811
    from caseorg_legal.arguments.models import EvidenceUse

    anchor = w["open_a"]
    use = EvidenceUse.objects.filter(anchor=anchor).first()
    kwargs = dict(user=w["user"], proceeding=Proceeding.objects.get(code="X1"), destination="local_ai")
    Anchor.objects.filter(pk=anchor.pk).update(quote=ORDERS[0])
    for ref in (f"anchor:{anchor.pk}", f"use:{use.pk}"):
        made = left_out_tools.call("propose_graph_suggestion", {
            "kind": "proposition", "payload": {"text": "It was said", "claim": "claim:A1"}, "rationale": "r",
            "citations": [{"ref": ref, "role": "describes"}]}, **kwargs)
        assert made["error"] == left_out_tools.REFUSED


def test_the_built_in_model_cannot_choose_a_passage_it_was_not_given():
    refs, quotes = local_candidates.references({"ref": "claim:A1", "evidence": [
        {"anchor": "anchor:2", "label": "EV-1", "quote": left_out.NOTE}, {"anchor": "anchor:3", "quote": "The gate was shut."}]})
    assert quotes == {"anchor:3": "The gate was shut."} and "anchor:2" not in refs
