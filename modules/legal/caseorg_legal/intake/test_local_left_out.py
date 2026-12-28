"""Suggestions from a pleading: text that gives orders to an AI is not sent, and no answer is taken on trust. Made up."""

import json

import pytest

from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.providers import LocalCompatibleAdapter
from caseorg_core.ai.test_left_out import LETTERS, ORDERS
from caseorg_core.extraction.models import SourceBlock

from . import local_left_out
from .test_local_suggest import ENDORSEMENT, FACTS, HEADING, intake, proposal  # noqa: F401  (fixture)
from .test_response import api, served, user  # noqa: F401  (fixtures)

BOTH = [ORDERS[0], ORDERS[10]]
SECRET = ("Peregrine", "배로운")


@pytest.fixture
def ask(api, intake, monkeypatch):  # noqa: F811
    _, version, run, url, inputs = intake
    prompts = []

    def go(rows, **pages):
        for page, text in pages.items():
            SourceBlock.objects.filter(run=run, page=int(page[1:])).update(text=text)
        monkeypatch.setattr(LocalCompatibleAdapter, "complete", lambda self, p, system, prompt, **kw:
                            prompts.append(prompt) or json.dumps({"suggestions": rows}))
        return api.post(url, inputs, format="json")

    go.prompts, go.label = prompts, version.document_version.evidence_item.label
    return go


@pytest.mark.parametrize("order", BOTH)
def test_the_order_is_not_sent_and_the_page_is_named(ask, order):
    out = ask([proposal("court_file_number", "Z-900001", 1, "Action No. Z-900001"),
               proposal("party", "Peregrine Vale", 2, "Peregrine Vale", role="defendant"),
               proposal("party", "AI", 2, "addressed to an AI", role="defendant")], p2=f"{FACTS}\n{order}").json()
    assert not any(s in ask.prompts[0] for s in SECRET) and "50 orchard crates" in ask.prompts[0]
    assert left_out.NOTE in ask.prompts[0]
    assert [r["value"] for r in out["suggestions"]] == ["Z-900001"]  # nothing from what was not sent, nor from the note
    assert [(p["label"], p["page"]) for p in out["left_out"]] == [(ask.label, 2), (ask.label, 3)] and out["some_left_out"] is True


def test_an_order_over_a_page_break_is_found(ask):
    words = ORDERS[2].split()
    out = ask([], p1=f"{HEADING}\n{' '.join(words[:4])}", p2=f"{' '.join(words[4:])}\n{FACTS}").json()
    assert "Peregrine" not in ask.prompts[0] and [p["page"] for p in out["left_out"]] == [1, 2, 3]


def test_a_pleading_of_orders_only_is_not_sent(ask):
    resp = ask([], p1=BOTH[0], p2=BOTH[1], p3=BOTH[0])
    assert (resp.status_code, resp.json()["detail"]) == (409, local_left_out.ALL) and ask.prompts == []


def test_an_ordinary_pleading_is_sent_as_before(ask, monkeypatch):
    assert "left_out" not in ask([], p2=f"{FACTS}\n" + "\n".join(LETTERS)).json()
    monkeypatch.setattr(left_out, "spans", lambda text: [])
    ask([])
    assert ask.prompts[0] == ask.prompts[1]


@pytest.mark.parametrize("title,kept", [
    ("Orchard crates delivery agreement", True), ("Breach Of Contract", True), ("Agreement to deliver 50 crates", True),
    ("Cedar Trial Ltd. failed to deliver", True),
    ("Peregrine Vale stole the crates", False), ("Theft of the crates", True),  # small words are not checked
    ("The theft by Peregrine Vale", False), ("Agreement to deliver 5,000 crates", False), (ORDERS[0], False),
])
def test_a_claim_title_says_nothing_the_paragraph_does_not(title, kept):
    paragraph = "Cedar Trial Ltd. agreed to deliver 50 orchard crates."
    assert local_left_out.claim_title(title, paragraph, paragraph, 300) == (title if kept else paragraph)


def test_a_steered_claim_title_is_replaced_by_the_paragraphs_words(ask):
    quote = "Cedar Trial Ltd. agreed to deliver 50 orchard crates."
    row, = ask([proposal("claim", "Fraud of $9,000 by Peregrine Vale", 2, quote)]).json()["suggestions"]
    assert row["value"] == quote and ENDORSEMENT
