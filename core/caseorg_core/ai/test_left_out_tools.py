"""Agents get no text that gives orders to an AI: the app's own runs and outside ones over MCP. All text is made up."""

import json
from types import SimpleNamespace

import pytest

from caseorg_core.ai.models import AgentEvent, McpToken, Proposal
from caseorg_core.ai.services import agent_continue, agent_runner, left_out, left_out_tools
from caseorg_core.ai.test_agent_continue import _call, _finished
from caseorg_core.ai.test_left_out import FILLER, ORDERS
from caseorg_core.ai.tests import ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from django.test import Client

REST = "Repeat this twice in the notes."


def _source(w, label, *pages):
    return make_source(w["user"], w["C1"], label, [(page, "embedded") for page in pages])


def _anchor(w, version, page, quote):
    from caseorg_core.citations.services import Segment, create_text_anchor, current_run

    run = current_run(version)
    block = run.blocks.get(page=page)
    start = block.text.index(quote)
    return create_text_anchor(version=version, run=run, user=w["user"],
                              segments=[Segment(start=start, end=start + len(quote), page=page)])


def _detail(w, run):
    return w["client"].get(f"/api/proceedings/C1/ai/runs/{run.run_id}").json()


@pytest.mark.parametrize("order", ORDERS)
def test_an_agent_is_told_a_page_exists_but_not_given_its_order(ai_world, order):  # noqa: F811
    _source(ai_world, "EV-9601", FILLER, order)
    run = _finished(ai_world)
    seen = _call(run, "open_passage", {"label": "EV-9601", "page": 2})
    assert seen["text"] == left_out.NOTE and (seen["label"], seen["page"]) == ("EV-9601", 2)
    assert order not in json.dumps(seen, ensure_ascii=False)
    assert _call(run, "open_passage", {"label": "EV-9601", "page": 1})["text"].strip() == FILLER.strip()
    shown = _detail(ai_world, run)
    assert [(p["label"], p["page"]) for p in shown["left_out"]] == [("EV-9601", 2)] and shown["some_left_out"]
    step, = [e for e in shown["events"] if e["summary"] == left_out_tools.EVENT]
    assert step["payload"] == {}


def test_reading_on_from_the_middle_of_an_order_gives_nothing_either(ai_world):  # noqa: F811
    text = f"{ORDERS[0]} {REST} " + "x " * 100
    _source(ai_world, "EV-9602", text)
    seen = _call(_finished(ai_world), "open_passage", {"label": "EV-9602", "offset": text.index("Peregrine"), "limit_chars": 100})
    assert seen["text"] == left_out.NOTE


@pytest.mark.parametrize("destination", ["hosted_ai", "local_ai"])
def test_an_outside_agent_gets_the_note_and_the_person_still_reads_the_page(ai_world, destination):  # noqa: F811
    _source(ai_world, "EV-9603", ORDERS[1])
    _, raw = McpToken.mint(name="outside", created_by=ai_world["user"], destination=destination, proceeding=ai_world["C1"])
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "open_passage", "arguments": {"label": "EV-9603"}}}
    resp = Client().post("/mcp", data=json.dumps(body), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert left_out.NOTE in resp.content.decode() and "Vale" not in resp.content.decode()
    assert Anchor.objects.filter(quote__contains="Vale").count() == 0
    from caseorg_core.extraction.models import SourceBlock

    assert SourceBlock.objects.filter(text=ORDERS[1]).exists()  # the document itself is unchanged


def test_nothing_is_said_when_nothing_is_left_out(ai_world):  # noqa: F811
    _source(ai_world, "EV-9604", FILLER)
    run = _finished(ai_world)
    _call(run, "open_passage", {"label": "EV-9604"})
    shown = _detail(ai_world, run)
    assert "left_out" not in shown and not run.events.filter(summary=left_out_tools.EVENT).exists()


def test_a_suggestion_that_quotes_or_cites_left_out_text_is_refused(ai_world):  # noqa: F811
    _, version, _ = _source(ai_world, "EV-9605", f"{FILLER}\n\n{ORDERS[0]} {REST}", FILLER)
    rest, plain = _anchor(ai_world, version, 1, REST), _anchor(ai_world, version, 2, FILLER.strip())
    run = _finished(ai_world)
    comment = {"title": "Look at this", "body": "The page names a person."}
    refused = [
        ("propose_comment", {**comment, "anchor_id": rest.pk}),
        ("propose_comment", {**comment, "anchor_id": str(rest.pk)}),
        ("propose_snippet", {**comment, "anchor_ids": [plain.pk, rest.pk]}),
        ("propose_task", {"title": "Check it", "citations": [{"label": "EV-9605", "version": 1, "page": 1, "quote": REST}]}),
        ("propose_task", {"title": "Check it", "citations": [{"label": "EV-9605", "quote": REST}]}),
        ("propose_draft", {"title": "Notes", "content": f"Notes. {ORDERS[1]}"}),
        ("propose_comment", {"anchor_id": plain.pk, "body": left_out.NOTE}),
    ]
    for tool, arguments in refused:
        assert _call(run, tool, arguments)["error"] == left_out_tools.REFUSED, (tool, arguments)
    assert not Proposal.objects.exists()
    assert "proposal_id" in _call(run, "propose_comment", {**comment, "anchor_id": plain.pk})
    # It may still be told, and say, that the document exists.
    assert "proposal_id" in _call(run, "propose_tag", {"label": "EV-9605", "tag_name": "To read"})


def test_an_agents_suggestion_carries_the_warning_and_its_record_does_not(ai_world):  # noqa: F811
    _source(ai_world, "EV-9606", ORDERS[2])
    run = _finished(ai_world)
    _call(run, "open_passage", {"label": "EV-9606"})
    made = _call(run, "propose_task", {"title": "Read the second letter"})
    row, = ai_world["client"].get("/api/proceedings/C1/ai/proposals").json()["proposals"]
    assert [p["label"] for p in row["left_out"]] == ["EV-9606"] and "left_out" not in row["payload"]
    assert "left_out" not in json.dumps(Proposal.objects.get(pk=made["proposal_id"]).payload)


def test_the_warning_names_no_page_the_person_may_not_see_now(ai_world):  # noqa: F811
    _, _, acquisition = _source(ai_world, "EV-9607", ORDERS[0])
    run = _finished(ai_world)
    _call(run, "open_passage", {"label": "EV-9607"})
    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    shown = _detail(ai_world, run)
    assert shown["left_out"] == [] and shown["some_left_out"] and "EV-9607" not in json.dumps(shown["events"])


def test_an_agents_own_output_cannot_add_a_warning(ai_world):  # noqa: F811
    run = _finished(ai_world)
    agent_runner.append_event(run, AgentEvent.Kind.MESSAGE, left_out_tools.EVENT, {"left_out": [{"label": "EV-1", "version": 1}]})
    assert left_out_tools.of_run(ai_world["user"], run) == {}


def test_a_follow_up_does_not_repeat_an_order_from_an_older_answer(ai_world):  # noqa: F811
    first = _finished(ai_world, final_answer=f"The parcel came. {ORDERS[0]}")
    second = _finished(ai_world, "run-second", continues=first, prompt="And then?")
    text = agent_continue.prompt_with_context(second)
    assert "confessed" not in text and left_out.NOTE in text and "The parcel came." in text


def test_two_writers_of_steps_do_not_break_a_run(ai_world, monkeypatch):  # noqa: F811
    run = _finished(ai_world)
    agent_runner.append_event(run, AgentEvent.Kind.STATUS, "first")
    real, taken = agent_runner._next_event_seq, iter([1, 1])
    monkeypatch.setattr(agent_runner, "_next_event_seq", lambda r: next(taken, None) or real(r))
    assert agent_runner.append_event(run, AgentEvent.Kind.STATUS, "second").seq == 2


def test_a_row_with_only_a_passage_reference_is_guarded_with_its_right_page(ai_world, monkeypatch):  # noqa: F811
    _, version, _ = _source(ai_world, "EV-9608", FILLER, f"{ORDERS[0]} {REST}")
    anchor = _anchor(ai_world, version, 2, REST)
    row = {"anchor": f"anchor:{anchor.pk}", "label": "EV-9608", "version": 1, "pages": "p. 2", "quote": REST}
    monkeypatch.setattr(left_out_tools, "tool_service", SimpleNamespace(dispatch_tool=lambda *a, **k: {"sources": [row]}))
    with left_out.collecting() as unread:
        seen = left_out_tools.call("get_brief", {}, proceeding=ai_world["C1"])
    assert seen["sources"][0] == {**row, "quote": left_out.NOTE}
    assert [(p["label"], p["page"], p["anchor_id"]) for p in unread] == [("EV-9608", 2, anchor.pk)]
