"""An AI's suggested list order becomes a saved view only when a person accepts it."""

import pytest

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import proposals, tools
from caseorg_core.chronology.models import Precision
from caseorg_core.chronology.services import create_event
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import SavedEvidenceView
from caseorg_core.documents.test_view_order import EVENTS, FILES, desk  # noqa: F401
from caseorg_core.review import policy
from caseorg_core.review.models import Restriction
from caseorg_core.sync import hooks

pytestmark = pytest.mark.django_db


def call(desk, name, args, destination=policy.LOCAL_AI):  # noqa: F811
    return tools.dispatch_tool(name, args, user=desk["user"], proceeding=desk["case"], destination=destination)


def ask(desk, name, order, title="By importance"):  # noqa: F811
    return call(desk, "propose_list_order", {"list": name, "title": title, "order": order, "rationale": "Main ones first"})


def decide(desk, made, action, **body):  # noqa: F811
    return desk["api"].post(f"/api/proceedings/OR1/ai/proposals/{made['proposal_id']}/{action}", body, format="json")


def test_the_agent_lists_rows_and_an_accepted_evidence_order_is_the_reviewer_s_view(desk):  # noqa: F811
    listed = call(desk, "list_rows_to_order", {"list": "evidence"})
    assert listed["total"] == 4 and listed["next_offset"] is None
    assert [r["id"] for r in listed["rows"]] == desk["labels"] and listed["rows"][0]["title"]
    a, _b, c, _d = desk["labels"]
    made = ask(desk, "evidence", [c, a])
    assert made["status"] == "pending" and not SavedEvidenceView.objects.exists()
    stored = Proposal.objects.get(pk=made["proposal_id"]).payload
    assert set(stored) == {"list", "ids"} and c not in str(stored)
    shown = desk["api"].get("/api/proceedings/OR1/ai/proposals").json()
    shown = next(p for p in shown["proposals"] if p["id"] == made["proposal_id"])
    assert [r["id"] for r in shown["payload"]["rows"]] == [c, a] and shown["payload"]["missing"] == 0
    done = decide(desk, made, "accept", title="Main letters", payload=shown["payload"])
    assert done.status_code == 200, done.content
    view = desk["api"].get(FILES).json()[0]
    assert view["name"] == "Main letters"
    assert view["definition"] == {"side": "all", "sort": "custom", "order": [c, a]}


def test_a_chronology_order_and_a_taken_name(desk):  # noqa: F811
    rows = call(desk, "list_rows_to_order", {"list": "chronology"})["rows"]
    ids = [r["id"] for r in rows]
    assert {r["title"] for r in rows} == {"Event 0", "Event 1", "Event 2"}
    made = ask(desk, "chronology", ids[::-1])
    assert decide(desk, made, "accept").status_code == 200
    order = desk["api"].get(EVENTS).json()[0]["definition"]["order"]
    assert [f"event:{pk}" for pk in order] == ids[::-1]
    again = ask(desk, "chronology", ids[1:])
    refused = decide(desk, again, "accept")
    assert refused.status_code == 409 and "name" in str(refused.json())
    assert Proposal.objects.get(pk=again["proposal_id"]).status == "pending"
    assert decide(desk, again, "reject").status_code == 200


def test_unknown_rows_are_refused_and_withheld_ones_are_not_named(desk):  # noqa: F811
    assert ask(desk, "evidence", ["EV-NOPE", desk["labels"][0]])["status"] == 404
    assert ask(desk, "chronology", ["12x", "event:1"])["status"] == 400
    assert ask(desk, "evidence", desk["labels"][:1])["status"] == 400
    assert ask(desk, "people", ["1", "2"])["status"] == 400
    made = ask(desk, "evidence", desk["labels"][:2])
    Restriction.objects.create(item=desk["items"][0], category=Restriction.Category.PRIVATE, basis="Synthetic",
                               created_by=desk["user"])
    hosted = call(desk, "list_rows_to_order", {"list": "evidence"}, destination=policy.HOSTED_AI)["rows"]
    assert hosted[0] == {"id": desk["labels"][0], "withheld": True}
    proposal = Proposal.objects.get(pk=made["proposal_id"])
    rows = proposals.get_proposal_handler(proposal.kind).render_review(desk["user"], proposal, policy.HOSTED_AI)[0]["rows"]
    assert [bool(r.get("withheld")) for r in rows] == [True, False]


def test_an_event_resting_on_a_withheld_source_is_not_described(desk):  # noqa: F811
    item = desk["items"][0]
    version = item.versions.get()
    anchor = Anchor.objects.create(version=version, page_start=1, page_end=1, quote="Letter 0", created_by=desk["user"])
    event = create_event(proceeding=desk["case"], user=desk["user"], description="From the sealed letter",
                         dates={"precision": Precision.UNKNOWN}, source={"anchor_id": anchor.pk, "this_case_only": True})
    before = {r["id"]: r for r in call(desk, "list_rows_to_order", {"list": "chronology"})["rows"]}
    assert before[f"event:{event.pk}"]["title"] == "From the sealed letter"
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis="Synthetic",
                               created_by=desk["user"])
    after = {r["id"]: r for r in call(desk, "list_rows_to_order", {"list": "chronology"},
                                      destination=policy.HOSTED_AI)["rows"]}
    assert after[f"event:{event.pk}"] == {"id": f"event:{event.pk}", "withheld": True}


def test_an_older_copy_is_not_sent_the_suggestion(desk):  # noqa: F811
    ask(desk, "evidence", desk["labels"][:2])
    assert proposals.get_proposal_handler(Proposal.Kind.LIST_ORDER)
    change = {"model": "ai.Proposal", "fields": {"kind": "list_order"}}
    assert not hooks.supports_batch([change], set())
    assert hooks.supports_batch([change], {"list-order-proposals-v1"})
