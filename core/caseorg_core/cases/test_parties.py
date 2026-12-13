"""S1 of the Start-a-case plan: label-only cases, optional court details, code aliases,
party details, groups that follow membership, and claim-party selections."""

from datetime import date, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from caseorg_core.cases import parties as svc
from caseorg_core.cases.models import (
    ClaimIssue,
    ClaimParty,
    Party,
    PartyAddress,
    PartyGroup,
    PartyIdentifier,
    PartyLink,
    Proceeding,
    ProceedingParty,
)
from caseorg_core.sync.registry import unclassified

COURT = "Supreme Court of British Columbia"


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


def _pp(proc, name, role, side, kind="organization", **kw):
    party = Party.objects.create(name=name, kind=kind)
    return ProceedingParty.objects.create(proceeding=proc, party=party, role=role, side=side, **kw)


# --- starting a case ---------------------------------------------------------------------


def test_start_case_needs_only_a_label(api):
    res = api.post("/api/proceedings", {"label": "Acme dispute"}, format="json")
    assert res.status_code == 201, res.json()
    body = res.json()
    assert body["label"] == "Acme dispute"
    assert body["code"] == "acme-dispute"
    assert body["court_file_number"] == "" and body["court"] == "" and body["title"] == ""
    assert body["title_is_custom"] is False
    assert body["parties"] == []


def test_label_is_required_when_nothing_else_names_the_case(api):
    res = api.post("/api/proceedings", {}, format="json")
    assert res.status_code == 400


def test_generated_codes_never_collide(api):
    codes = [api.post("/api/proceedings", {"label": "Acme dispute"}, format="json").json()["code"] for _ in range(3)]
    assert codes == ["acme-dispute", "acme-dispute-2", "acme-dispute-3"]


def test_a_long_label_gives_a_code_of_whole_words(api):
    codes = [api.post("/api/proceedings", {"label": "Riverstone kitchen dispute"}, format="json").json()["code"] for _ in range(2)]
    assert codes == ["riverstone-kitchen", "riverstone-kitchen-2"]


def test_two_unfiled_cases_in_the_same_court_are_allowed(api):
    for label in ("One", "Two"):
        res = api.post("/api/proceedings", {"label": label, "court": COURT}, format="json")
        assert res.status_code == 201


def test_court_file_number_is_still_unique_once_given(api):
    first = api.post("/api/proceedings", {"label": "One", "court": COURT, "court_file_number": "S-1"}, format="json")
    assert first.status_code == 201
    second = api.post("/api/proceedings", {"label": "Two"}, format="json").json()
    res = api.patch(
        f"/api/proceedings/{second['code']}", {"court": COURT, "court_file_number": "S-1"}, format="json"
    )
    assert res.status_code == 400
    # The database refuses it too, not only the API.
    with pytest.raises(IntegrityError), transaction.atomic():
        Proceeding.objects.create(label="Three", code="three", court=COURT, court_file_number="S-1")


def test_details_can_be_added_later(api):
    code = api.post("/api/proceedings", {"label": "Acme dispute"}, format="json").json()["code"]
    res = api.patch(
        f"/api/proceedings/{code}",
        {"court": COURT, "registry": "Vancouver", "court_file_number": "S-258101", "notes": "Started from emails"},
        format="json",
    )
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["court_file_number"] == "S-258101" and body["notes"] == "Started from emails"


def test_parties_before_filing_are_proposed_and_title_follows_them(api):
    res = api.post(
        "/api/proceedings",
        {
            "label": "Acme dispute",
            "parties": [
                {"name": "Jane Smith", "kind": "person", "role": "plaintiff", "side": "ours"},
                {"name": "Daniel Lee", "kind": "person", "role": "plaintiff", "side": "ours"},
                {"name": "Acme Holdings Ltd.", "kind": "organization", "role": "defendant", "side": "opposing"},
                {"name": "Beta Corp.", "kind": "organization", "role": "defendant", "side": "opposing"},
            ],
        },
        format="json",
    )
    body = res.json()
    assert {p["status"] for p in body["parties"]} == {"proposed"}
    assert body["title"] == "Jane Smith and Daniel Lee v. Acme Holdings Ltd. and Beta Corp."
    plaintiffs = sorted((p["order"], p["name"]) for p in body["parties"] if p["role"] == "plaintiff")
    assert plaintiffs == [(1, "Jane Smith"), (2, "Daniel Lee")]


def test_older_clients_sending_code_and_title_still_work(api):
    res = api.post(
        "/api/proceedings",
        {"code": "SC-01", "title": "Smith v. Acme", "court": COURT, "court_file_number": "S-2"},
        format="json",
    )
    body = res.json()
    assert res.status_code == 201
    assert body["label"] == "Smith v. Acme" and body["title_is_custom"] is True


def test_renamed_code_keeps_old_links_working(api):
    code = api.post("/api/proceedings", {"label": "Acme dispute"}, format="json").json()["code"]
    res = api.patch(f"/api/proceedings/{code}", {"code": "ACME"}, format="json")
    assert res.status_code == 200 and res.json()["code"] == "ACME"
    old = api.get(f"/api/proceedings/{code}")
    assert old.status_code == 200 and old.json()["code"] == "ACME"
    # The old code can't be given to another case while it still points here.
    other = api.post("/api/proceedings", {"label": "Other", "code": code}, format="json")
    assert other.status_code == 400
    # Renaming back reuses the alias.
    assert api.patch("/api/proceedings/ACME", {"code": code}, format="json").status_code == 200


# --- claims and parties ------------------------------------------------------------------


def test_claim_can_exist_before_any_party(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach of contract")
    assert claim.advanced_by is None and claim.party_links.count() == 0


def test_lead_party_is_kept_in_the_selection(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    smith = _pp(proc, "Jane Smith", "plaintiff", "ours", kind="person")
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach", advanced_by=smith)
    assert list(claim.party_links.values_list("relation", "party_id")) == [("advanced_by", smith.id)]


def test_claim_party_targets_exactly_one_party_or_group(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach")
    with pytest.raises(IntegrityError), transaction.atomic():
        ClaimParty.objects.create(claim=claim, relation="against")


def test_group_follows_membership_and_flags_later_additions(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    acme = _pp(proc, "Acme Holdings Ltd.", "defendant", "opposing")
    beta = _pp(proc, "Beta Corp.", "defendant", "opposing")
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Conspiracy")
    defendants = svc.role_group(proc, "defendant")
    svc.set_claim_selection(claim, "against", party_ids=[], group_ids=[defendants.id])

    park = _pp(
        proc, "R. Park", "defendant", "opposing", kind="person", added_on=date.today() + timedelta(days=30)
    )
    covered = {c.party.id: c for c in svc.covered_parties(claim, "against")}
    assert set(covered) == {acme.id, beta.id, park.id}
    assert covered[park.id].added_after_selection is True
    assert covered[acme.id].added_after_selection is False
    assert covered[acme.id].via_group == defendants

    # A removed defendant drops out of the group.
    beta.status = ProceedingParty.Status.REMOVED
    beta.save()
    assert beta.id not in {c.party.id for c in svc.covered_parties(claim, "against")}


def test_individuals_and_custom_groups(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    acme = _pp(proc, "Acme Holdings Ltd.", "defendant", "opposing")
    park = _pp(proc, "R. Park", "defendant", "opposing", kind="person")
    beta = _pp(proc, "Beta Corp.", "defendant", "opposing")
    acme_group = PartyGroup.objects.create(
        proceeding=proc, name="Acme defendants", defined_term="the Acme Defendants",
        parent=svc.role_group(proc, "defendant"),
    )
    svc.add_group_member(acme_group, acme)
    svc.add_group_member(acme_group, park)
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Conversion")
    svc.set_claim_selection(claim, "against", party_ids=[beta.id], group_ids=[acme_group.id])
    covered = {c.party.id: c.via_group for c in svc.covered_parties(claim, "against")}
    assert covered == {beta.id: None, acme.id: acme_group, park.id: acme_group}

    # Narrowing to one individual drops the group row.
    svc.set_claim_selection(claim, "against", party_ids=[beta.id], group_ids=[])
    assert [c.party.id for c in svc.covered_parties(claim, "against")] == [beta.id]


def test_selection_refuses_parties_from_another_case(db):
    a = Proceeding.objects.create(label="A", code="a")
    b = Proceeding.objects.create(label="B", code="b")
    outsider = _pp(b, "Outsider Inc.", "defendant", "opposing")
    claim = ClaimIssue.objects.create(proceeding=a, local_id="A1", title="X")
    with pytest.raises(ValueError):
        svc.set_claim_selection(claim, "against", party_ids=[outsider.id], group_ids=[])


def test_role_group_members_cannot_be_listed_by_hand(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    acme = _pp(proc, "Acme Holdings Ltd.", "defendant", "opposing")
    with pytest.raises(ValueError):
        svc.add_group_member(svc.role_group(proc, "defendant"), acme)


# --- details around a party --------------------------------------------------------------


def test_identifiers_are_normalised_for_matching(db):
    p = Party.objects.create(name="Jane Smith", kind="person")
    phone = PartyIdentifier.objects.create(party=p, kind="phone", value="+1 (604) 555-0100", is_contact=True, label="mobile")
    email = PartyIdentifier.objects.create(party=p, kind="email", value="Jane.Smith@Example.test", is_contact=True)
    assert phone.normalized == "+16045550100"
    assert email.normalized == "jane.smith@example.test"
    with pytest.raises(IntegrityError), transaction.atomic():
        PartyIdentifier.objects.create(party=p, kind="email", value="jane.smith@example.test")


def test_addresses_can_be_general_or_for_one_case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    p = Party.objects.create(name="Acme Holdings Ltd.", kind="organization")
    PartyAddress.objects.create(party=p, kind="registered", line1="100 Example St", city="Vancouver")
    PartyAddress.objects.create(party=p, proceeding=proc, kind="service", line1="200 Sample Ave")
    assert p.addresses.filter(proceeding__isnull=True).count() == 1
    assert proc.party_addresses.get().kind == "service"


def test_party_links_connect_people_and_organisations(db):
    park = Party.objects.create(name="R. Park", kind="person")
    acme = Party.objects.create(name="Acme Holdings Ltd.", kind="organization")
    PartyLink.objects.create(from_party=park, to_party=acme, kind="director")
    assert acme.links_in.get().from_party == park
    with pytest.raises(IntegrityError), transaction.atomic():
        PartyLink.objects.create(from_party=park, to_party=park, kind="other")


def test_every_new_model_is_classified_for_sync(db):
    assert unclassified() == []


# --- S3: parties register API ------------------------------------------------------------


def _start(api, label="Acme dispute"):
    return api.post("/api/proceedings", {"label": label}, format="json").json()["code"]


def test_similar_name_asks_first_then_create_new_or_reuse(api):
    a = _start(api, "A")
    b = _start(api, "B")
    add = {"name": "Acme Holdings Ltd.", "kind": "organization", "role": "defendant", "side": "opposing"}
    assert api.post(f"/api/proceedings/{a}/parties", add, format="json").status_code == 201
    # Each case is independent by default: adding the same name in case B creates a separate party
    # without colliding with case A.
    separate = api.post(f"/api/proceedings/{b}/parties", {**add, "name": "ACME Holdings Limited"}, format="json")
    assert separate.status_code == 201
    assert Party.objects.filter(name__icontains="acme").count() == 2

    # Same-case duplicate still asks (409) before duplicating or reusing.
    same_case_ask = api.post(
        f"/api/proceedings/{a}/parties",
        {**add, "name": "ACME Holdings Limited", "role": "third_party"},
        format="json",
    )
    assert same_case_ask.status_code == 409
    cand = same_case_ask.json()["candidates"][0]
    assert cand["name"] == "Acme Holdings Ltd." and cand["score"] == 1.0 and cand["cases"] == ["A"]

    # Opting into cross-case linking (include_other_cases=True) surfaces candidates from other cases
    # so the user can explicitly reuse an existing record if desired.
    c = _start(api, "C")
    opt_in = api.post(
        f"/api/proceedings/{c}/parties",
        {**add, "name": "ACME Holdings Limited", "include_other_cases": True},
        format="json",
    )
    assert opt_in.status_code == 409
    reuse = api.post(f"/api/proceedings/{c}/parties", {**add, "party_id": cand["party_id"]}, format="json")
    assert reuse.status_code == 201
    assert Party.objects.filter(name__icontains="acme").count() == 2

    # Or the user says it's someone else in the same case.
    new = api.post(
        f"/api/proceedings/{a}/parties", {**add, "name": "Acme Holding Ltd", "create_new": True, "role": "third_party"},
        format="json",
    )
    assert new.status_code == 201
    assert Party.objects.filter(name__icontains="acme").count() == 3


def test_similar_endpoint_for_the_add_form(api):
    a = _start(api, "A")
    b = _start(api, "B")
    api.post(
        f"/api/proceedings/{a}/parties",
        {"name": "Jane Smith", "kind": "person", "role": "plaintiff", "side": "ours", "create_new": True},
        format="json",
    )
    res = api.get("/api/parties/similar", {"name": "jane smyth", "kind": "person"})
    assert [r["name"] for r in res.json()] == ["Jane Smith"]
    # Scoped to a case, another case's party is not returned.
    assert [r["name"] for r in api.get("/api/parties/similar", {"name": "jane smyth", "proceeding": a}).json()] == ["Jane Smith"]
    assert api.get("/api/parties/similar", {"name": "jane smyth", "proceeding": b}).json() == []
    assert api.get("/api/parties/similar", {"name": "Zed"}).json() == []


def test_edit_party_case_fields_and_shared_fields(api):
    code = _start(api)
    body = api.post(
        f"/api/proceedings/{code}/parties",
        {"name": "Jane Smith", "kind": "person", "role": "plaintiff", "side": "ours", "create_new": True},
        format="json",
    ).json()
    pp_id = body["added_id"]
    res = api.patch(
        f"/api/proceedings/{code}/parties/{pp_id}",
        {"short_name": "Smith", "notes": "Lead plaintiff", "party_notes": "Prefers email", "representative": "",
         "added_on": "2026-12-01", "status": "named"},
        format="json",
    )
    assert res.status_code == 200, res.json()
    d = res.json()
    assert (d["short_name"], d["notes"], d["party_notes"], d["added_on"], d["status"]) == (
        "Smith", "Lead plaintiff", "Prefers email", "2026-12-01", "named"
    )
    # Removed status only through remove/restore.
    assert api.patch(f"/api/proceedings/{code}/parties/{pp_id}", {"status": "removed"}, format="json").status_code == 400
    # A party from another case can't be reached through this case.
    other = _start(api, "Other")
    assert api.get(f"/api/proceedings/{other}/parties/{pp_id}").status_code == 404


def test_second_role_for_the_same_person(api):
    code = _start(api)
    first = api.post(
        f"/api/proceedings/{code}/parties",
        {"name": "Acme Holdings Ltd.", "kind": "organization", "role": "defendant", "side": "opposing", "create_new": True},
        format="json",
    ).json()
    party_id = next(p["party_id"] for p in first["parties"])
    res = api.post(
        f"/api/proceedings/{code}/parties",
        {"party_id": party_id, "role": "plaintiff_cc", "side": "opposing"},
        format="json",
    )
    assert res.status_code == 201
    detail = api.get(f"/api/proceedings/{code}/parties/{res.json()['added_id']}").json()
    assert [r["role"] for r in detail["other_roles"]] == ["defendant"]
    dup = api.post(f"/api/proceedings/{code}/parties", {"party_id": party_id, "role": "defendant", "side": "opposing"}, format="json")
    assert dup.status_code == 400


def test_remove_keeps_referenced_party_and_deletes_unreferenced(api):
    code = _start(api)
    proc = Proceeding.objects.get(code=code)
    smith = _pp(proc, "Jane Smith", "plaintiff", "ours", kind="person")
    acme = _pp(proc, "Acme Holdings Ltd.", "defendant", "opposing")
    beta = _pp(proc, "Beta Corp.", "defendant", "opposing", order=2)
    svc.refresh_title(proc)  # title_is_custom is False for a label-only case
    ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach", advanced_by=smith)
    claim = ClaimIssue.objects.get(local_id="A1", proceeding=proc)
    svc.set_claim_selection(claim, "against", party_ids=[acme.id], group_ids=[])

    refs = api.get(f"/api/proceedings/{code}/parties/{acme.id}").json()["references"]
    assert refs == [{"model": "cases.ClaimParty", "label": "claim", "count": 1}]

    res = api.post(f"/api/proceedings/{code}/parties/{acme.id}/remove", {"removed_on": "2027-01-05"}, format="json")
    assert res.json()["result"] == "removed"
    acme.refresh_from_db()
    assert acme.status == "removed" and str(acme.removed_on) == "2027-01-05"

    res = api.post(f"/api/proceedings/{code}/parties/{beta.id}/remove", {}, format="json")
    assert res.json()["result"] == "deleted"
    assert not ProceedingParty.objects.filter(pk=beta.id).exists()
    assert Party.objects.filter(name="Beta Corp.").exists()  # the organization itself stays in the People list

    proc.refresh_from_db()
    assert proc.title == "Jane Smith v. —"

    restored = api.post(f"/api/proceedings/{code}/parties/{acme.id}/restore", format="json").json()
    assert restored["status"] == "proposed" and restored["removed_on"] is None
    proc.refresh_from_db()
    assert proc.title == "Jane Smith v. Acme Holdings Ltd."


def test_party_list_includes_details(api):
    code = _start(api)
    api.post(
        f"/api/proceedings/{code}/parties",
        {"name": "Jane Smith", "kind": "person", "role": "plaintiff", "side": "ours", "create_new": True},
        format="json",
    )
    rows = api.get(f"/api/proceedings/{code}/parties").json()
    assert rows[0]["name"] == "Jane Smith" and rows[0]["references"] == [] and rows[0]["other_cases"] == []
