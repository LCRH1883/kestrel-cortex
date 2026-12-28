"""The table of evidence in both linked cases: what each uses it for, and nothing either may not see."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import Restriction
from caseorg_core.review.services import record_assessment

from . import shared_evidence
from .test_linked_cases import PAGE, anchor_in, copy_to, item, linked  # noqa: F401  (fixtures)
from .tests import client, link, procs, user  # noqa: F401  (fixtures)


@pytest.fixture
def link_id(client):  # noqa: F811
    return linked(client).json()["id"]


def table(client, link_id, code="C1", **params):  # noqa: F811
    return client.get(f"/api/proceedings/{code}/linked-cases/{link_id}/evidence", params)


def rows(client, link_id, code="C1", **params):  # noqa: F811
    res = table(client, link_id, code, **params)
    assert res.status_code == 200, res.content
    assert res.json()["total"] == len(res.json()["rows"])
    return res.json()["rows"]


def use(client, code, label, claim, direction):  # noqa: F811
    res = link(client, code, claim=claim, anchor_id=anchor_in(client, code, label), direction=direction,
               explanation="Private reasoning")
    assert res.status_code == 201, res.content
    return res.json()["id"]


@pytest.fixture
def both(client, procs, item, link_id):  # noqa: F811
    """EV-8001 of C1 copied to C3, used the opposite way there. Its number in C3."""
    label = copy_to(client)
    ClaimIssue.objects.create(proceeding=procs["C3"], local_id="Z1", title="No approval was pending")
    use(client, "C1", "EV-8001", "A2", "supports")
    use(client, "C3", label, "Z1", "contradicts")
    return label


def there(procs, label):  # noqa: F811
    return EvidenceItem.objects.get(proceeding=procs["C3"], label=label)


def test_a_row_shows_both_uses_and_where_they_differ_from_either_side(client, link_id, both):  # noqa: F811
    res = table(client, link_id)
    body = res.json()
    assert (body["total"], body["page"], body["page_size"], body["case"]["code"]) == (1, 1, 100, "C3")
    (row,) = body["rows"]
    assert (row["label"], row["basis"], row["basis_label"]) == ("EV-8001", "copy_sent", "Copy sent to C3")
    assert (row["kind"], row["file_name"], row["other_version"]) == ("pdf", "EV-8001.pdf", False)
    assert [(u["direction"], u["target"]["local_id"]) for u in row["here"]["uses"]] == [("supports", "A2")]
    (copy,) = row["there"]
    assert (copy["label"], copy["flags"], copy["more"]) == (both, [], 0)
    assert copy["copied_at"]
    assert [(u["direction"], u["target"]["local_id"]) for u in copy["uses"]] == [("contradicts", "Z1")]
    assert row["differs"] == ["Supports A2 here; contradicts Z1 there."]
    assert "Private reasoning" not in res.content.decode()

    (back,) = rows(client, link_id, "C3")
    assert (back["label"], back["basis_label"]) == (both, "Copy received from C1")
    assert back["there"][0]["label"] == "EV-8001" and back["differs"] == ["Contradicts Z1 here; supports A2 there."]


def test_same_file_is_listed_and_differs_narrows_the_list(client, user, procs, link_id, both):  # noqa: F811
    for case, label in (("C1", "EV-8100"), ("C3", "EV-8200")):
        make_source(user, procs[case], label, [(PAGE, "embedded")], blob_seed="received twice")
    make_source(user, procs["C3"], "EV-8300", [(PAGE, "embedded")], blob_seed="only there")
    assert [(r["label"], r["basis_label"]) for r in rows(client, link_id)] == [
        ("EV-8001", "Copy sent to C3"), ("EV-8100", "Same file")]
    assert [r["label"] for r in rows(client, link_id, show="differs")] == ["EV-8001"]
    same = rows(client, link_id)[1]
    assert same["here"] == {"uses": [], "more": 0}
    assert (same["there"][0]["uses"], same["there"][0]["copied_at"], same["differs"]) == ([], None, [])


def test_court_documents_and_letters_are_not_in_the_table(client, procs, link_id, both):  # noqa: F811
    EvidenceItem.objects.filter(pk=there(procs, both).pk).update(area="court_documents")
    assert rows(client, link_id) == [] == rows(client, link_id, "C3")


@pytest.mark.parametrize("side", ["C1", "C3"])
@pytest.mark.parametrize("hide", ["sealed", "trashed", "withdrawn"])
def test_an_item_hidden_in_either_case_leaves_no_trace(client, procs, link_id, both, side, hide):  # noqa: F811
    empty = table(client, link_id, show="differs", page=2).json()
    hidden = there(procs, both) if side == "C3" else EvidenceItem.objects.get(proceeding=procs["C1"], label="EV-8001")
    if hide == "sealed":
        Restriction.objects.create(item=hidden, category="sealed", basis="Order", created_by=hidden.created_by)
    elif hide == "trashed":
        EvidenceItem.objects.filter(pk=hidden.pk).update(trashed_at=timezone.now())
    else:
        UseGrant.objects.filter(acquisition__evidence_item=hidden).update(status=UseGrant.Status.REVOKED)
    for code in ("C1", "C3"):
        body = table(client, link_id, code).json()
        assert (body["total"], body["rows"]) == (0, [])
        assert set(body) == set(empty), "nothing says that something was left out"


def test_a_hidden_use_is_neither_shown_nor_counted(client, user, procs, link_id, both):  # noqa: F811
    from .models import EvidenceUse

    ClaimIssue.objects.create(proceeding=procs["C3"], local_id="Z2", title="Second")
    second = use(client, "C3", both, "Z2", "supports")
    assert rows(client, link_id)[0]["there"][0]["more"] == 1
    EvidenceUse.objects.filter(pk=second).update(review_status=EvidenceUse.ReviewStatus.CONFLICT)
    assert rows(client, link_id)[0]["there"][0]["more"] == 0
    EvidenceUse.objects.filter(proceeding=procs["C3"]).update(review_status=EvidenceUse.ReviewStatus.CONFLICT)
    (row,) = rows(client, link_id)
    assert row["there"][0]["uses"] == [] and row["there"][0]["more"] == 0 and row["differs"] == []


def test_marks_of_the_other_case_are_named_and_never_hide_the_row(client, user, procs, link_id, both):  # noqa: F811
    copy = there(procs, both)
    record_assessment(item=copy, user=user, state="asserted", grounds=["solicitor_client"],
                      private_rationale="Secret reason", proceeding=procs["C3"])
    Restriction.objects.create(item=copy, category="discovery_use", basis="Secret order", created_by=user)
    res = table(client, link_id)
    assert res.json()["rows"][0]["there"][0]["flags"] == ["Not for court in C3", "Restricted in C3"]
    assert "Secret" not in res.content.decode()


def test_unknown_foreign_and_unreadable_cases_answer_alike(client, link_id, both, monkeypatch):  # noqa: F811
    answers = [table(client, link_id + 1000), table(client, link_id, "C2")]
    for closed in ("C1", "C3"):
        monkeypatch.setattr("caseorg_legal.arguments.api_linked.can",
                            lambda actor, action, case=None, closed=closed: case.code != closed)
        answers.append(table(client, link_id))
    assert {(a.status_code, a.content) for a in answers} == {(404, answers[0].content)}


def test_file_panel_answers_not_there_for_a_case_the_reader_may_not_open(client, link_id, both, monkeypatch):  # noqa: F811
    monkeypatch.setattr("caseorg_legal.arguments.linked_cases.can", lambda *a, **k: False)
    (row,) = client.get("/api/proceedings/C1/evidence/EV-8001/linked-cases").json()
    assert row["used"] is False and "matches" not in row


def test_the_table_is_read_only_and_checks_what_it_is_asked(client, link_id, both):  # noqa: F811
    url = f"/api/proceedings/C1/linked-cases/{link_id}/evidence"
    assert client.post(url, {}, format="json").status_code == 405
    for bad in ({"show": "same"}, {"page": "0"}, {"page": "x"}, {"page": "99999999999999999999"}):
        assert client.get(url, bad).status_code == 400, bad


def test_pages_and_queries_do_not_grow_with_the_rows(client, user, procs, link_id, monkeypatch):  # noqa: F811
    def fill(start, stop):
        for n in range(start, stop):
            for case in ("C1", "C3"):
                make_source(user, procs[case], f"EV-9{n:03}", [(PAGE, "embedded")], blob_seed=f"file {n}")
            use(client, "C1", f"EV-9{n:03}", "A2", "supports")

    def count():
        with CaptureQueriesContext(connection) as ctx:
            found = rows(client, link_id)
        return len(found), len(ctx)

    fill(0, 5)
    five, few = count()
    fill(5, 50)
    fifty, many = count()
    assert (five, fifty) == (5, 50)
    assert many == few

    monkeypatch.setattr(shared_evidence, "PAGE_SIZE", 20)
    third = table(client, link_id, page=3).json()
    assert (third["total"], len(third["rows"]), third["rows"][0]["label"]) == (50, 10, "EV-9040")
