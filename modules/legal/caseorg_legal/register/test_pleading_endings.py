"""Pleadings that end or change without a newer version: supplements, withdrawal, striking out, consolidation."""

from datetime import date

import pytest

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.documents.models import UseGrant
from caseorg_legal.analysis.services.link_targets import _Pleadings

from .claim_paragraphs import claim_register_paragraphs
from .models import DocumentFamilyVersion, ParagraphClaimLink, ProceduralEvent
from .reconstruction import reconstruct_register_as_of
from .services import add_family_version, confirm_paragraph_comparison, propose_paragraph_comparison, record_procedural_event
from .test_pleading_history import DEPOSIT, DELIVERED, LETTER, ORDERED, SUPPLIER, TRESPASS, Case
from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401
from .version_edit import update_family_version, update_procedural_event

pytestmark = pytest.mark.django_db


@pytest.fixture
def world(api_user, two_proceedings, api_client):  # noqa: F811
    return Case(two_proceedings[0], api_user, api_client)


def _event(world, family, kind, day, **extra):
    return record_procedural_event(world.case, world.user, {"event_kind": kind, "event_date": day, **extra}, family.id)


def _targets(world):
    """(family, paragraph) of everything new evidence may be matched to."""
    return set(_Pleadings(world.case, None).paragraphs.values_list("family_version__family_id", "text"))


def _as_of(world, day):
    body = reconstruct_register_as_of(world.case, day, actor=world.user)
    return ({f["id"]: f for f in body["families"]}, {f["id"]: f for f in body["undated_families"]}, body)


@pytest.fixture
def two(world):
    family = world.family()
    v1, _ = world.version(family, 1, date(2024, 1, 10), [SUPPLIER, ORDERED, TRESPASS])
    v2, paras = world.version(family, 2, date(2024, 3, 5), [SUPPLIER, ORDERED, DEPOSIT], current=True)
    return family, v1, v2, paras


def test_a_supplement_is_read_with_the_version_it_adds_to(world, two):
    family, v1, v2, paras = two
    added = add_family_version(world.case, family.id, world.user, {
        "role": "supplement", "meaningful_date": "2024-04-02", "make_current": True, "display_label": "Supplement"})
    v2.refresh_from_db()
    assert v2.is_current and v2.status == "active" and not added.is_current and added.status == "active"
    extra = added.paragraphs.create(part="Part 1", label="1", text=DELIVERED, order=1, created_by=world.user)

    body = world.get(family)
    assert body["shown"]["version_id"] == v2.id and body["headline"] == "This is the version in force now."
    assert [v["version_id"] for v in body["read_with"]] == [added.id]
    body = world.get(family, version=added.id)
    assert body["shown"]["standing"] == "added" and "read together with v2 (2024-03-05)" in body["headline"]
    assert [row["state"] for row in body["paragraphs"]] == [None] and "compared_with" not in body
    # Nothing of the first version is reported as taken out because a supplement followed.
    assert world.get(family, version=v1.id)["counts"] == {"unchanged": 2, "removed": 1, "added": 1}
    assert world.get(family, date="2024-03-20")["read_with"] == []
    assert world.get(family, date="2024-04-02")["shown"]["version_id"] == v2.id

    assert {(family.id, t) for t in (SUPPLIER, ORDERED, DEPOSIT, DELIVERED)} == _targets(world)
    claim = ClaimIssue.objects.create(proceeding=world.case, local_id="C-1", title="Price")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=extra, created_by=world.user)
    row = claim_register_paragraphs(claim)[0]
    assert row["standing"] == "added" and row["is_current"] and row["in_force"] is None

    now, _, result = _as_of(world, "2024-04-30")
    assert [p["text"] for s in now[family.id]["supplements_as_of"] for p in s["paragraphs"]] == [DELIVERED]
    assert len(now[family.id]["paragraphs"]) == 3 and now[family.id]["later_version_count"] == 0
    assert {a["version_id"]: a["is_operative_as_of"] for a in result["activity_timeline_as_of"] if a.get("version_id")} == {
        v1.id: False, v2.id: True, added.id: True}
    assert [c["local_id"] for c in result["claims_as_of"]] == ["C-1"]
    assert _as_of(world, "2024-03-30")[0][family.id]["supplements_as_of"] == []

    for old, new in ((v2, added), (added, v2)):
        with pytest.raises(ValueError, match="nothing to compare"):
            propose_paragraph_comparison(family, old, new, world.user)
        with pytest.raises(ValueError, match="nothing to compare"):
            confirm_paragraph_comparison(family, old, new, [], world.user)
    with pytest.raises(ValueError, match="read together"):
        update_family_version(world.case, family.id, added.id, {"make_current": True})


def test_a_supplement_marked_current_before_still_leaves_the_pleading_in_force(world, two):
    family, _, v2, _ = two
    DocumentFamilyVersion.objects.filter(id=v2.id).update(is_current=False, status="historical")
    world.version(family, 3, date(2024, 4, 2), [DELIVERED], current=True, role="supplement", predecessor=v2)
    assert world.get(family)["shown"]["version_id"] == v2.id
    assert (family.id, ORDERED) in _targets(world) and (family.id, DELIVERED) in _targets(world)
    v4, _ = world.version(family, 4, date(2024, 6, 1), [SUPPLIER, LETTER], role="amended")
    DocumentFamilyVersion.objects.filter(family=family, is_current=True).update(is_current=False)
    DocumentFamilyVersion.objects.filter(id=v4.id).update(is_current=True, status="active")
    body = world.get(family)
    assert body["shown"]["version_id"] == v4.id and body["read_with"] == []
    assert {v["version_number"]: v["standing"] for v in body["versions"]} == {
        1: "replaced", 2: "replaced", 3: "added_before", 4: "in_force"}


@pytest.mark.parametrize("kind,words", [("struck_out", "was struck out"), ("withdrawn", "was withdrawn or discontinued")])
def test_an_ended_pleading_was_in_force_until_that_day_and_can_come_back(world, two, kind, words):
    family, v1, v2, paras = two
    claim = ClaimIssue.objects.create(proceeding=world.case, local_id="C-1", title="Price")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=paras[0], created_by=world.user)
    event = _event(world, family, kind, "2024-05-01")
    body = world.get(family)
    assert body["shown"]["version_id"] == v2.id and body["operative"] is None and body["ended"]["date"] == "2024-05-01"
    assert body["headline"] == f"This document is no longer in force: it {words} on 2024-05-01. This was its last version."
    assert body["versions"][1]["in_force"] == {"from": "2024-03-05", "to": "2024-05-01"}
    assert body["versions"][1]["standing"] == "ended"
    body = world.get(family, version=v1.id)
    assert body["compared_with"]["version_id"] == v2.id and body["shown"]["standing"] == "replaced"
    assert world.get(family, date="2024-04-30")["notes"] == []
    assert f"Nothing was in force on 2024-05-01. v2 (2024-03-05) {words}" in world.get(family, date="2024-05-01")["notes"][0]
    assert _targets(world) == set()
    row = claim_register_paragraphs(claim)[0]
    assert (row["standing"], row["is_current"], row["in_force"]) == ("ended", False, None)

    now, others, _ = _as_of(world, "2024-05-01")
    assert family.id not in now and others[family.id]["status"] == "ended" and words in others[family.id]["reason"]
    assert family.id in _as_of(world, "2024-04-30")[0]
    listed = world.api.get(f"/api/proceedings/{world.case.code}/documents", {"as_of": "2024-06-01"}).json()
    row = next(row for row in listed["items"] if row["id"] == family.id)  # it stays in the court file
    assert row["ended"]["text"] == f"{words} on 2024-05-01"
    assert world.api.get(f"/api/proceedings/{world.case.code}/documents/{family.id}").json()["ended"]["kind"] == kind
    assert len(claim_register_paragraphs(claim)) == 1

    back = _event(world, family, "reinstated", "2024-07-01")
    assert world.get(family)["headline"] == "This is the version in force now." and _targets(world)
    assert world.get(family, date="2024-06-01")["notes"]
    assert world.get(family, date="2024-07-01")["notes"] == []
    back.delete()
    event.event_date = None
    event.save()
    assert "no date recorded" in world.get(family)["headline"]
    assert "the date isn't recorded" in world.get(family, date="2024-04-30")["notes"][0]


def test_an_amendment_filed_after_a_strike_is_in_force(world, two):
    family, _, v2, _ = two
    _event(world, family, "struck_out", "2024-05-01")
    v3 = add_family_version(world.case, family.id, world.user, {"role": "amended", "meaningful_date": "2024-05-20"})
    v3.paragraphs.create(part="Part 1", label="1", text=SUPPLIER, order=1, created_by=world.user)
    assert world.get(family)["headline"] == "This is the version in force now."
    assert world.get(family, date="2024-05-10")["shown"]["version_id"] == v2.id
    assert "Nothing was in force" in world.get(family, date="2024-05-10")["notes"][0]
    assert world.get(family, date="2024-05-20")["shown"]["version_id"] == v3.id
    assert _targets(world) == {(family.id, SUPPLIER)}


def test_a_version_marked_withdrawn_uses_the_recorded_day(world, two):
    family, _, v2, _ = two
    _event(world, family, "withdrawn", "2024-05-01")
    DocumentFamilyVersion.objects.filter(id=v2.id).update(status="withdrawn")
    assert world.get(family, date="2024-04-30")["shown"]["version_id"] == v2.id
    assert "was withdrawn or discontinued on 2024-05-01" in world.get(family)["headline"]


def test_two_claims_consolidated_into_one_point_to_it_and_back(world, two):
    family, _, v2, _ = two
    second = world.family("Second claim")
    world.version(second, 1, date(2024, 2, 1), [LETTER], current=True)
    joined = world.family("Consolidated claim")
    world.version(joined, 1, date(2024, 6, 1), [SUPPLIER, ORDERED, LETTER], current=True)
    for old in (family, second):
        _event(world, old, "replaced", "2024-06-01", replaced_by_id=joined.id)
    body = world.get(family)
    assert body["ended"]["replaced_by"] == {"id": joined.id, "label": "Consolidated claim"}
    assert "it was replaced by Consolidated claim on 2024-06-01" in body["headline"]
    assert [(d["id"], d["date"]) for d in world.get(joined)["replaces"]] == [(family.id, "2024-06-01"), (second.id, "2024-06-01")]
    assert {pk for pk, _ in _targets(world)} == {joined.id}
    now, others, _ = _as_of(world, "2024-06-01")
    assert set(now) == {joined.id} and "Consolidated claim" in others[second.id]["reason"]
    assert set(_as_of(world, "2024-05-31")[0]) == {family.id, second.id}

    for payload, words in (({}, "Choose the document"), ({"replaced_by_id": family.id}, "replace itself")):
        with pytest.raises(ValueError, match=words):
            _event(world, family, "replaced", "2024-06-01", **payload)
    with pytest.raises(ValueError, match="already recorded"):
        _event(world, joined, "replaced", "2024-06-01", replaced_by_id=family.id)
    with pytest.raises(ValueError, match="Choose the document this is about"):
        record_procedural_event(world.case, world.user, {"event_kind": "struck_out", "event_date": "2024-06-01"})


def test_the_name_of_a_document_closed_to_the_case_is_not_given_away(world, two):
    family = two[0]
    item, document = _make_evidence(world.user, world.case, "CD-0901", "Sealed file", area="court_documents")
    sealed = world.family("Sealed consolidated claim")
    world.version(sealed, 1, date(2024, 6, 1), [LETTER], current=True, document_version=document)
    _event(world, family, "replaced", "2024-06-01", replaced_by_id=sealed.id)
    assert "Sealed consolidated claim" in world.get(family)["headline"]
    UseGrant.objects.filter(acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    assert "was replaced by another document on 2024-06-01" in world.get(family)["headline"]
    for url in (f"documents/{family.id}/history", f"documents/{family.id}", "court-timeline", "register/as-of?date=2024-07-01"):
        res = world.api.get(f"/api/proceedings/{world.case.code}/{url}")
        assert "replaced" in res.content.decode()
        assert res.status_code == 200, url
        assert "Sealed consolidated" not in res.content.decode(), url


def test_changes_the_wording_does_not_show_are_named(world, two):
    family, v1, v2, _ = two
    _event(world, family, "amended_orally", "2024-05-01", notes="Leave to plead interest")
    _event(world, family, "struck_in_part", "2024-05-09", notes="Paragraph 3")
    assert world.get(family)["notes"] == [
        "An oral amendment was granted on 2024-05-01: Leave to plead interest. The wording below doesn't show it.",
        "Part of this document was struck out on 2024-05-09: Paragraph 3. The wording below doesn't show it."]
    assert len(world.get(family, date="2024-05-02")["notes"]) == 1
    assert world.get(family, version=v1.id)["notes"] == []
    v3 = add_family_version(world.case, family.id, world.user, {"role": "amended", "meaningful_date": "2024-06-01"})
    v3.paragraphs.create(part="Part 1", label="1", text=SUPPLIER, order=1, created_by=world.user)
    assert world.get(family)["notes"] == []  # the amended version is taken to include them


def test_a_short_correction_is_questioned(world, two):
    family, _, v2, _ = two
    DocumentFamilyVersion.objects.filter(id=v2.id).update(is_current=False, status="superseded")
    world.version(family, 3, date(2024, 4, 1), [TRESPASS], current=True, role="correction")
    assert "has 1 of the 3 paragraphs of v2" in world.get(family)["notes"][0]


def test_later_events_never_become_the_date_of_a_version(world):
    family = world.family()
    world.version(family, 1, None, [SUPPLIER], current=True)
    event = _event(world, family, "struck_out", "2024-05-01")
    assert world.get(family)["versions"][0]["date"] is None
    update_procedural_event(world.case, family.id, event.id, {"event_kind": "filed"})
    assert ProceduralEvent.objects.get(id=event.id).replaced_by_id is None
    assert world.get(family)["versions"][0]["date"] == "2024-05-01"
