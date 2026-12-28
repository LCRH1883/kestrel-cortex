"""Inbox → AI suggestions: who made an evidence link (a rule or an AI model), and the document it comes from."""

import pytest

from caseorg_core.ai.models import Proposal
from caseorg_core.documents.models import UseGrant
from caseorg_legal.arguments.test_evidence_link_proposals import linkage, propose  # noqa: F401
from caseorg_legal.arguments.tests import client, procs, source, user  # noqa: F401

from .models import LinkBasis
from .services import link_ai_direction, link_combination_reading, link_ledger_direction, link_text_matching
from .services.evidence_matching import ASSERTION_RULE, RECEIPT_RULE

URL = "/api/proceedings/C1/inbox/suggestions"
WORDING = [
    link_text_matching.RULE, link_ledger_direction.RULE, ASSERTION_RULE, RECEIPT_RULE,
    "selected-claim-literal-v1", "selected-claim-ranked-text-v1",
]
MODEL = [
    link_ai_direction.AI_RULE, link_combination_reading.RULE,
    "selected-claim-multi-passage-v1",  # passages the model read together
    "selected-claim-meaning-context-v1", "selected-claim-hybrid-context-v1",  # found by meaning, with a model
    "a-rule-nobody-listed-v1",
]


def _row(client, tail=""):  # noqa: F811
    row, = [r for r in client.get(URL + tail).json()["results"] if r["source"] == "proposal"]
    return row


@pytest.mark.parametrize(("rule", "maker"), [*((r, "rule") for r in WORDING), *((r, "ai") for r in MODEL)])
def test_a_link_says_who_made_it(user, client, linkage, rule, maker):  # noqa: F811
    propose(user, linkage, rule=rule, rationale="Exact reference in the passage.")
    assert _row(client)["made_by"] == maker


def test_a_link_saved_after_choosing_a_copy_does_not_claim_a_rule(user, client, linkage):  # noqa: F811
    # It keeps the literal rule and no reason, however the passage was found, so the app cannot tell.
    propose(user, linkage, rule="selected-claim-literal-v1")
    assert _row(client)["made_by"] == "ai"


def test_a_link_shows_its_document_until_the_file_is_hidden(user, client, linkage):  # noqa: F811
    proposal = propose(user, linkage, rule=WORDING[0], rationale="Matching statement found.")
    label = linkage[3].evidence_item.label
    assert _row(client)["from"] == label
    assert client.post(f"/api/proceedings/C1/ai/proposals/{proposal.pk}/reject", {}, format="json").status_code == 200
    decided = _row(client, "?status=rejected")
    assert (decided["from"], decided["made_by"]) == (label, "rule")
    UseGrant.objects.filter(proceeding=linkage[0]).update(status=UseGrant.Status.REVOKED)
    body = client.get(URL + "?status=all")
    assert not body.json()["results"] and label not in body.content.decode()


def test_other_proposals_stay_ai_and_name_no_document(user, client, linkage):  # noqa: F811
    Proposal.objects.create(proceeding=linkage[0], kind=Proposal.Kind.CLAIM, title="Late notice", created_by=user)
    row = _row(client)
    assert row["made_by"] == "ai" and "from" not in row


def test_naming_the_maker_costs_the_same_for_one_link_or_many(user, client, linkage):  # noqa: F811
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from caseorg_legal.analysis.models import FactualProposition

    propose(user, linkage, rule=WORDING[0], rationale="Matching statement found.")
    client.get(URL)
    with CaptureQueriesContext(connection) as one:
        client.get(URL)
    for n in range(12):
        fact = FactualProposition.objects.create(
            proceeding=linkage[0], local_id=f"P-{n}", text=f"Made-up fact {n}.", created_by=user)
        propose(user, (linkage[0], fact, *linkage[2:]), rule=WORDING[0], rationale="Matching statement found.")
    assert LinkBasis.objects.count() == 13
    with CaptureQueriesContext(connection) as many:
        assert len(client.get(URL).json()["results"]) == 13
    ledger = [q["sql"] for q in many.captured_queries if '"rule"' in q["sql"] and "SELECT" in q["sql"][:7]]
    assert len(ledger) == len([q for q in one.captured_queries if '"rule"' in q["sql"] and "SELECT" in q["sql"][:7]])
    assert len(many) <= len(one) + 13, "at most the one target check each fact already costs"
