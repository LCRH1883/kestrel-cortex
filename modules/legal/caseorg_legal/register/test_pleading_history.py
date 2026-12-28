"""What a pleading said in an earlier version or on an earlier date, and what became of each paragraph since."""

from datetime import date

import pytest

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.documents.models import UseGrant

from .models import (
    DocumentClass, DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor, ParagraphClaimLink,
    ParagraphMapping,
)
from .services import confirm_paragraph_comparison, propose_paragraph_comparison
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

pytestmark = pytest.mark.django_db

ORDERED = "On March 3, 2024 the defendant ordered 400 pallets of slate tiles."
DEPOSIT = "On March 9, 2024 the defendant agreed to pay a deposit of $12,500."
DELIVERED = "The plaintiff delivered the pallets on April 2, 2024 and the defendant refused to pay invoice 881."
TRESPASS = "The plaintiff also seeks damages for trespass to its storage yard."
SUPPLIER = "The plaintiff is a supplier of roofing tiles based in Burnaby."
LETTER = "The defendant acknowledged invoice 881 in writing on May 1, 2024."


class Case:
    def __init__(self, case, user, api):
        self.case, self.user, self.api = case, user, api

    def family(self, title="Claim", *, code="nocc", branch="main", **extra):
        doc_type, _ = DocumentType.objects.get_or_create(
            code=code, defaults={"name": title, "home_class": DocumentClass.PLEADINGS, "is_pleading": True})
        return DocumentFamily.objects.create(
            proceeding=self.case, doc_type=doc_type, home_class=DocumentClass.PLEADINGS, display_label=title,
            branch=branch, created_by=self.user, **extra)

    def version(self, family, number, day, texts, *, current=False, status=None, role=None, **extra):
        version = DocumentFamilyVersion.objects.create(
            family=family, version_number=number, meaningful_date=day,
            role=role or ("amended" if number > 1 else "primary_text"),
            status=status or ("active" if current else "superseded"), is_current=current, created_by=self.user, **extra)
        rows = texts.items() if isinstance(texts, dict) else ((str(n), t) for n, t in enumerate(texts, start=1))
        paras = [ParagraphAnchor.objects.create(
            family_version=version, part="Part 1", label=label, text=text, order=n, created_by=self.user,
        ) for n, (label, text) in enumerate(rows, start=1)]
        return version, paras

    def get(self, family, status=200, **params):
        res = self.api.get(f"/api/proceedings/{self.case.code}/documents/{family.id}/history", params)
        assert res.status_code == status, res.content
        return res.json()


@pytest.fixture
def world(api_user, two_proceedings, api_client):  # noqa: F811
    return Case(two_proceedings[0], api_user, api_client)


def _states(body):
    return {row["label"]: (row["state"], [now["label"] for now in row["now"]]) for row in body["paragraphs"]}


def _confirm(world, family, old, new):
    rows = propose_paragraph_comparison(family, old, new, world.user)
    confirm_paragraph_comparison(family, old, new, [
        {"id": m.id, "kind": m.kind, "old_paragraph_id": m.old_paragraph_id, "new_paragraph_id": m.new_paragraph_id}
        for m in rows], world.user)


@pytest.fixture
def three(world):
    """v1 → v2 joins, splits, takes out and renumbers → v3 puts one back and adds one."""
    family = world.family()
    v1, one = world.version(family, 1, date(2024, 1, 10), [SUPPLIER, ORDERED, DEPOSIT, DELIVERED, TRESPASS, LETTER])
    v2, two = world.version(family, 2, date(2024, 3, 5), [
        SUPPLIER,
        "On March 3, 2024 the defendant ordered 400 pallets of slate tiles, and on March 9, 2024 agreed to pay a "
        "deposit of $12,500.",
        "The plaintiff delivered the pallets on April 2, 2024.", "The defendant refused to pay invoice 881.", LETTER,
    ])
    v3, last = world.version(family, 3, date(2024, 6, 1), [
        SUPPLIER, two[1].text, two[2].text, two[3].text, "Interest is claimed under the Court Order Interest Act.",
        LETTER, TRESPASS,
    ], current=True)
    return family, (v1, one), (v2, two), (v3, last)


def _snapshot():
    return (list(ParagraphAnchor.objects.order_by("id").values()), list(ParagraphMapping.objects.values()),
            list(DocumentFamilyVersion.objects.order_by("id").values()))


@pytest.mark.parametrize("confirmed", [False, True])
def test_every_kind_of_change_is_traced_through_two_amendments(world, three, confirmed):
    family, (v1, one), (v2, _), (v3, last) = three
    if confirmed:
        _confirm(world, family, v1, v2)
        _confirm(world, family, v2, v3)
    before = _snapshot()
    body = world.get(family, version=v1.id)
    assert _states(body) == {
        "1": ("unchanged", ["1"]), "2": ("merged", ["2"]), "3": ("merged", ["2"]), "4": ("split", ["3", "4"]),
        "5": ("put_back", ["7"]),
        "6": ("unchanged", ["6"]),  # ¶ 5 in between, and back to its own number
    }
    assert [s["to_locator"] for s in body["paragraphs"][5]["steps"]] == ["¶ 5", "¶ 6"]
    assert _states(world.get(family, version=three[2][0].id))["5"] == ("renumbered", ["6"])
    assert [p["text"] for p in body["paragraphs"]] == [p.text for p in one]
    assert [(p["label"], p["first_version_number"]) for p in body["added_since"]] == [("5", 3)]
    assert body["counts"] == {
        "unchanged": 2, "merged": 2, "split": 1, "put_back": 1, "added": 1}
    back = body["paragraphs"][4]["steps"]
    assert [(s["kind"], s["to_version_number"], s["to_locator"]) for s in back] == [
        ("removed", 2, None), ("put_back", 3, "¶ 7")]
    # The put-back link is always worked out from the wording, so it never claims a person checked it.
    assert back[0]["checked"] is confirmed and back[1]["checked"] is False
    assert body["paragraphs"][0]["checked"] is confirmed
    assert body["unchecked"] is True
    assert "v3 (2024-06-01), is in force now" in body["headline"]
    assert _snapshot() == before


def test_a_date_shows_the_version_in_force_that_day_with_its_numbers(world, three):
    family, (v1, _), (v2, two), (v3, _) = three
    for day, version in (("2024-01-10", v1), ("2024-03-04", v1), ("2024-03-05", v2), ("2024-05-31", v2),
                         ("2024-06-01", v3)):
        body = world.get(family, date=day)
        assert (body["shown"]["version_id"], body["on"]) == (version.id, day)
        assert body["notes"] == []
    body = world.get(family, date="2024-04-01")
    assert [(p["label"], p["text"]) for p in body["paragraphs"]] == [(p.label, p.text) for p in two]
    assert [s["from_locator"] for s in body["paragraphs"][1]["earlier"]] == ["¶ 2", "¶ 3"]
    # Taken out before this version and put back after it: new since then, but not new to the pleading.
    added = {p["label"]: p for p in body["added_since"]}
    assert set(added) == {"5", "7"}
    assert added["7"]["first_version_number"] == 1 and added["7"]["steps"][-1]["kind"] == "put_back"
    assert added["5"]["first_version_number"] == 3
    early = world.get(family, date="2023-12-31")
    assert early["shown"] is None and early["paragraphs"] == []
    assert "The first dated one is v1 (2024-01-10)" in early["notes"][0]
    ranges = {v["version_number"]: v["in_force"] for v in body["versions"]}
    assert ranges == {1: {"from": "2024-01-10", "to": "2024-03-05"}, 2: {"from": "2024-03-05", "to": "2024-06-01"},
                      3: {"from": "2024-06-01", "to": None}}


def test_a_paragraph_link_opens_its_exact_version_and_names_the_newer_one(world, three):
    family, (v1, one), _, (v3, last) = three
    claim = ClaimIssue.objects.create(proceeding=world.case, local_id="A1", title="Trespass")
    ParagraphClaimLink.objects.create(paragraph=one[4], claim=claim, created_by=world.user)
    body = world.get(family, paragraph=one[4].id)
    assert body["shown"]["version_id"] == v1.id and body["shown"]["standing"] == "replaced"
    assert body["operative"]["version_id"] == v3.id
    assert body["paragraphs"][4]["claims"][0]["local_id"] == "A1"
    brief = world.api.get(f"/api/proceedings/{world.case.code}/claims/A1/brief").json()["register_pleaded"]
    assert [(p["id"], p["is_current"], p["standing"], p["in_force"]["version_id"]) for p in brief] == [
        (one[4].id, False, "replaced", v3.id)]
    now = world.get(family, paragraph=last[0].id)
    assert now["headline"] == "This is the version in force now." and now["added_since"] == []
    assert world.get(family)["shown"]["version_id"] == v3.id


def test_undated_returned_proposed_and_withdrawn_versions_are_never_passed_off_as_in_force(world):
    family = world.family()
    v1, _ = world.version(family, 1, date(2024, 1, 10), [SUPPLIER, ORDERED])
    returned, _ = world.version(family, 2, date(2024, 2, 1), [SUPPLIER], status="returned")
    undated, _ = world.version(family, 3, None, [SUPPLIER, ORDERED, DEPOSIT], current=True)
    proposed, _ = world.version(family, 4, None, [SUPPLIER, DEPOSIT], status="proposed", role="proposed")
    body = world.get(family, date="2024-02-15")
    assert body["shown"]["version_id"] == v1.id
    assert body["notes"] == ["v3 has no date, so it may already have been in force."]
    body = world.get(family, version=returned.id)
    assert "never took effect" in body["headline"] and _states(body)["1"] == ("unchanged", ["1"])
    assert [p["label"] for p in body["added_since"]] == ["2", "3"]
    body = world.get(family, version=proposed.id)
    assert body["headline"].startswith("This version isn't filed or in force. Another version, v3")
    DocumentFamilyVersion.objects.filter(id=undated.id).update(status="withdrawn", meaningful_date=date(2024, 3, 1))
    body = world.get(family, date="2024-04-01")
    assert body["shown"]["version_id"] == v1.id and body["operative"] is None
    assert "marked withdrawn" in body["notes"][0] and "No version is recorded as in force now" in body["headline"]


def test_a_stamped_copy_stands_for_the_wording_it_copies(world):
    family = world.family()
    v1, paras = world.version(family, 1, date(2024, 1, 10), [SUPPLIER, ORDERED], status="historical")
    copy, _ = world.version(family, 2, date(2024, 1, 12), [], current=True, role="stamped_copy", predecessor=v1)
    body = world.get(family, version=copy.id)
    assert [p["text"] for p in body["paragraphs"]] == [SUPPLIER, ORDERED]
    assert "The wording shown is from v1" in body["notes"][0]
    assert world.get(family, paragraph=paras[0].id)["shown"]["standing"] == "in_force"


def test_people_who_only_compared_versions_further_apart_are_believed(world, three):
    family, (v1, one), _, (v3, last) = three
    confirm_paragraph_comparison(family, v1, v3, [
        {"kind": "changed", "old_paragraph_id": one[0].id, "new_paragraph_id": last[4].id}], world.user)
    row = world.get(family, version=v1.id)["paragraphs"][0]
    assert (row["state"], [n["label"] for n in row["now"]], row["checked"]) == ("changed", ["5"], True)


def test_versions_whose_file_is_closed_to_the_case_stay_closed(world):
    family = world.family()
    item, document = _make_evidence(world.user, world.case, "CD-0900", "Secret title", area="court_documents")
    v1, _ = world.version(family, 1, date(2024, 1, 10), [SUPPLIER])
    v2, secret = world.version(family, 2, date(2024, 3, 1), ["Sealed wording"], current=True,
                               document_version=document, title="Secret title")
    assert world.get(family)["shown"]["version_id"] == v2.id
    UseGrant.objects.filter(acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    for params in ({}, {"version": v1.id}, {"date": "2024-04-01"}):
        res = world.api.get(f"/api/proceedings/{world.case.code}/documents/{family.id}/history", params)
        body, text = res.json(), res.content.decode()
        assert body["shown"]["version_id"] == v1.id and body["operative"] is None
        assert "Secret title" not in text and "Sealed" not in text and "CD-0900" not in text
        assert "can't be opened in this case" in body["headline"]
    assert "may be incomplete" in body["notes"][-1]
    world.get(family, 404, version=v2.id)
    world.get(family, 404, paragraph=secret[0].id)


def test_bad_requests_and_other_cases_are_refused(world, three, two_proceedings):  # noqa: F811
    family = three[0]
    world.get(family, 400, date="last week")
    world.get(family, 400, version="abc")
    other = two_proceedings[1]
    assert world.api.get(f"/api/proceedings/{other.code}/documents/{family.id}/history").status_code == 404
