"""Linked cases: separate cases that may use the same evidence, with read-only sight of each other's use."""

import datetime

import pytest

from caseorg_core.cases.models import ClaimIssue, ProceedingLink
from caseorg_core.chronology.models import Event, EventAccount
from caseorg_core.citations.models import SourceComment
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.services import record_assessment
from caseorg_core.sync.registry import unclassified

from .models import Argument, ArgumentEvidence, EvidenceUse
from .tests import PAGE, anchor, client, link, procs, user  # noqa: F401  (fixtures)


@pytest.fixture
def item(user, procs):
    """EV-8001 visible only in C1."""
    return make_source(user, procs["C1"], "EV-8001", [(PAGE, "embedded")])[0]


def linked(client, a="C1", b="C3", **body):
    return client.post(f"/api/proceedings/{a}/linked-cases", {"code": b, **body}, format="json")


def panel(client, code="C1", label="EV-8001"):
    return client.get(f"/api/proceedings/{code}/evidence/{label}/linked-cases")


def also_use(client, code="C1", case="C3", labels=("EV-8001",)):
    return client.post(f"/api/proceedings/{code}/evidence-to-linked-case", {"case": case, "labels": list(labels)}, format="json")


def copy_to(client, **kw):
    """Copy the item to the linked case; its number there."""
    return also_use(client, **kw).json()["sent"][0]["to_label"]


def anchor_in(client, code, label):
    start = PAGE.index("The approval")
    body = {"label": label, "version": 1, "page": 1, "start": start, "end": start + 38}
    resp = client.post(f"/api/proceedings/{code}/anchors", body, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()["id"]


def test_link_shows_on_both_cases_and_can_be_edited_and_removed(client, procs):
    res = linked(client, kind="related", note="Same contract")
    assert res.status_code == 201, res.content
    body = res.json()
    assert (body["case"]["code"], body["kind_label"], body["note"]) == ("C3", "Related action", "Same contract")
    other_side = client.get("/api/proceedings/C3/linked-cases").json()
    assert [r["case"]["code"] for r in other_side] == ["C1"]

    assert linked(client, "C3", "C1").status_code == 400, "already linked, from either end"
    assert linked(client, "C1", "C1").status_code == 400
    assert linked(client, kind="nonsense", b="C2").status_code == 400

    patched = client.patch(f"/api/proceedings/C3/linked-cases/{body['id']}", {"kind": "appeal"}, format="json")
    assert patched.json()["kind_label"] == "Appeal or review"
    assert client.delete(f"/api/proceedings/C2/linked-cases/{body['id']}").status_code == 404, "not C2's link"
    assert client.delete(f"/api/proceedings/C1/linked-cases/{body['id']}").status_code == 204
    assert client.get("/api/proceedings/C3/linked-cases").json() == []


def test_nothing_is_visible_in_a_linked_case_until_used_there(client, item):
    linked(client)
    (row,) = panel(client).json()
    assert (row["link_id"], row["case"]["code"], row["used"]) == (ProceedingLink.objects.get().id, "C3", False)
    assert "uses" not in row
    assert client.get("/api/proceedings/C3/evidence/EV-8001").status_code == 404
    assert panel(client, "C3").status_code == 404, "the view only covers items the current case can see"

    res = also_use(client)
    assert res.status_code == 200, res.content
    assert res.json()["used"] == ["EV-8001"]
    there = res.json()["sent"][0]["to_label"]
    assert client.get(f"/api/proceedings/C3/evidence/{there}").status_code == 200
    assert panel(client).json()[0]["used"] is True, "the copy there is the same item"
    assert panel(client, "C3", there).json()[0]["used"] is True, "and is recognised from the other side"
    assert also_use(client).json()["already"] == ["EV-8001"]
    assert also_use(client, case="C2").status_code == 400, "C2 is not linked"
    assert also_use(client, labels=["EV-NOPE"]).json()["missing"] == ["EV-NOPE"]


def test_linked_case_use_is_shown_read_only_and_opposite_use_differs(client, user, procs, item):
    linked(client)
    label = copy_to(client)
    a, b = anchor(client), anchor_in(client, "C3", label)
    assert link(client, claim="A2", anchor_id=a, direction="supports").status_code == 201
    ClaimIssue.objects.create(proceeding=procs["C3"], local_id="Z1", title="No approval was pending")
    there = link(client, "C3", claim="Z1", anchor_id=b, direction="contradicts", explanation="Read as a refusal")
    assert there.status_code == 201, there.content
    use = EvidenceUse.objects.get(pk=there.json()["id"])
    arg = Argument.objects.create(
        proceeding=procs["C3"], claim=use.claim, side="ours", title="The request was refused", author=user
    )
    ArgumentEvidence.objects.create(argument=arg, evidence_use=use, role="supports")
    SourceComment.objects.create(proceeding=procs["C3"], anchor_id=b, body="Check who sent this", created_by=user)
    for code, day, passage in (("C1", 3, a), ("C3", 4, b)):
        event = Event.objects.create(description="Approval status", date_start=datetime.date(2025, 5, day), created_by=user)
        EventAccount.objects.create(
            event=event, proceeding=procs[code], anchor_id=passage, date_start=datetime.date(2025, 5, day), created_by=user
        )
    before = (EvidenceUse.objects.count(), Argument.objects.count(), SourceComment.objects.count(), EventAccount.objects.count())

    (row,) = panel(client).json()
    assert row["used"] is True and row["case"]["code"] == "C3"
    assert [(u["target"]["local_id"], u["direction"], u["explanation"]) for u in row["uses"]] == [
        ("Z1", "contradicts", "Read as a refusal")
    ]
    assert row["uses"][0]["label"] == label, "links open the other case's own copy"
    assert [x["title"] for x in row["arguments"]] == ["The request was refused"]
    assert [n["body"] for n in row["notes"]] == ["Check who sent this"]
    assert [e["event"] for e in row["events"]] == ["Approval status"]
    assert row["differs"][0] == "Supports A2 here; contradicts Z1 there."
    assert row["differs"][1].startswith("The same passage is dated") and "here and" in row["differs"][1]

    # Reading changes nothing, and nothing from C1 appears in C3's own records.
    assert before == (EvidenceUse.objects.count(), Argument.objects.count(), SourceComment.objects.count(), EventAccount.objects.count())
    assert client.post("/api/proceedings/C1/evidence/EV-8001/linked-cases", {}, format="json").status_code == 405
    assert [u["target"] for u in client.get(f"/api/proceedings/C3/evidence-uses?label={label}&v=1").json()] == ["Z1"]


def picker(client, code="C1", label="EV-8001"):
    links = client.get(f"/api/proceedings/{code}/record-links?source=evidence:{label}").json()["links"]
    return [(d["url"], d["reference"]) for d in links if d["group"] == "Other cases"]


def test_a_file_the_other_case_got_on_its_own_is_the_same_file_only_by_its_content(client, user, procs, item):
    linked(client)
    make_source(user, procs["C3"], "EV-8001", [("Unrelated", "embedded")], blob_seed="another file")
    assert panel(client).json()[0]["used"] is False, "the same number in another case is another document"
    assert picker(client) == []

    # The same bytes, received by C3 on its own: the panel, sending and the link picker all say so.
    _, _, there = make_source(user, procs["C3"], "EV-8444", [(PAGE, "embedded")], blob_seed="EV-8001")
    (row,) = panel(client).json()
    assert row["used"] is True
    assert row["matches"] == [
        {"label": "EV-8444", "basis": "same_file", "basis_label": "Same file", "other_version": False}]
    assert also_use(client).json()["already_map"] == {"EV-8001": "EV-8444"}
    assert picker(client) == [("/c/C3/evidence/EV-8444", "C3 · EV-8444")]

    # Once C3 may not see its file, every one of them answers as if it never had it.
    UseGrant.objects.filter(acquisition=there).update(status=UseGrant.Status.REVOKED)
    (row,) = panel(client).json()
    assert row["used"] is False and "matches" not in row
    assert picker(client) == []
    assert also_use(client).json()["already"] == []


def test_link_picker_offers_a_copy_unless_it_is_not_for_court_there(client, user, procs, item):
    linked(client)
    label = copy_to(client)
    assert picker(client) == [(f"/c/C3/evidence/{label}", f"C3 · {label}")]
    assert picker(client, "C3", label) == [("/c/C1/evidence/EV-8001", "C1 · EV-8001")]
    record_assessment(item=EvidenceItem.objects.get(proceeding=procs["C3"], label=label), user=user, state="asserted",
                      grounds=["solicitor_client"], proceeding=procs["C3"])
    assert picker(client) == []


def test_unlinking_ends_the_view_but_keeps_items_already_used(client, item):
    link_id = linked(client).json()["id"]
    label = copy_to(client)
    client.delete(f"/api/proceedings/C1/linked-cases/{link_id}")
    assert panel(client).json() == []
    assert client.get(f"/api/proceedings/C3/evidence/{label}").status_code == 200


def test_proceeding_link_is_classified_for_sync(db):
    assert "cases.ProceedingLink" not in unclassified()
