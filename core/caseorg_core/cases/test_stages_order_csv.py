"""CF6/CF9 in core: case stages board (moves in the activity log), claim order and event counts, people CSV."""

import csv
import io
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import people_csv
from caseorg_core.cases.models import CaseStage, ClaimIssue, Party, PartyIdentifier, Proceeding, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventLink

PASSWORD = "a-long-test-password"


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password=PASSWORD)


@pytest.fixture
def api(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def case(db):
    return Proceeding.objects.create(label="Harbourline v. Calder", code="HV")


# ------------------------------------------------------------------ stages


def test_default_stages_are_seeded_and_a_move_is_audited(api, case):
    stages = api.get("/api/case-stages").json()
    assert [s["name"] for s in stages] == ["New", "Active", "Waiting", "Closed"]
    waiting = next(s for s in stages if s["name"] == "Waiting")

    res = api.post("/api/proceedings/HV/stage", {"stage": waiting["id"]}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["stage_name"] == "Waiting"
    detail = api.get("/api/proceedings/HV").json()
    assert (detail["stage"], detail["stage_name"]) == (waiting["id"], "Waiting")

    assert api.post("/api/proceedings/HV/stage", {"stage": None}, format="json").status_code == 200
    moves = list(AuditEvent.objects.filter(action="case.stage_changed").order_by("id"))
    assert [(m.detail["from"], m.detail["to"]) for m in moves] == [("No stage", "Waiting"), ("Waiting", "No stage")]
    assert moves[0].proceeding_code == "HV" and moves[0].actor_label == "tester"
    # Only the stage changed.
    case.refresh_from_db()
    assert (case.label, case.status, case.stage_id) == ("Harbourline v. Calder", "active", None)


def test_moving_to_the_same_stage_writes_nothing_and_unknown_stage_is_refused(api, case):
    first = api.get("/api/case-stages").json()[0]
    api.post("/api/proceedings/HV/stage", {"stage": first["id"]}, format="json")
    api.post("/api/proceedings/HV/stage", {"stage": first["id"]}, format="json")
    assert AuditEvent.objects.filter(action="case.stage_changed").count() == 1
    assert api.post("/api/proceedings/HV/stage", {"stage": 99999}, format="json").status_code == 400
    assert api.post("/api/proceedings/HV/stage", {"stage": "New"}, format="json").status_code == 400


def test_customise_stages_rename_hide_add_reorder(api, case):
    stages = api.get("/api/case-stages").json()
    first = stages[0]
    assert api.patch(f"/api/case-stages/{first['id']}", {"name": "New matter"}, format="json").json()["name"] == "New matter"
    assert api.patch(f"/api/case-stages/{first['id']}", {"name": "active"}, format="json").status_code == 400
    assert api.patch(f"/api/case-stages/{first['id']}", {"hidden": True}, format="json").json()["hidden"] is True
    added = api.post("/api/case-stages", {"name": "Appeal"}, format="json")
    assert added.status_code == 201 and added.json()["position"] == 5
    ids = [s["id"] for s in api.get("/api/case-stages").json()]
    new_order = [ids[-1], *ids[:-1]]
    assert [s["id"] for s in api.post("/api/case-stages/order", {"ids": new_order}, format="json").json()] == new_order
    assert api.post("/api/case-stages/order", {"ids": new_order[:-1]}, format="json").status_code == 400
    assert CaseStage.objects.count() == 5
    assert AuditEvent.objects.filter(action="case.stages_changed").count() == 4


# ------------------------------------------------------------------ claim order and event counts


def _claims(case, n=3):
    return [ClaimIssue.objects.create(proceeding=case, local_id=f"A{i}", title=f"Claim {i}", order=i) for i in range(1, n + 1)]


def test_move_up_down_and_set_order(api, case):
    _claims(case)
    assert api.post("/api/proceedings/HV/claims/order", {"local_id": "A3", "move": "up"}, format="json").json()["order"] == ["A1", "A3", "A2"]
    assert [c["local_id"] for c in api.get("/api/proceedings/HV/claims").json()] == ["A1", "A3", "A2"]
    # Moving the first one up changes nothing.
    assert api.post("/api/proceedings/HV/claims/order", {"local_id": "A1", "move": "up"}, format="json").json()["order"] == ["A1", "A3", "A2"]
    # Dragging sends the full order; claims left out keep their place after.
    assert api.post("/api/proceedings/HV/claims/order", {"local_ids": ["A2"]}, format="json").json()["order"] == ["A2", "A1", "A3"]
    rows = api.get("/api/proceedings/HV/claims").json()
    assert [(c["local_id"], c["order"]) for c in rows] == [("A2", 1), ("A1", 2), ("A3", 3)]
    assert api.post("/api/proceedings/HV/claims/order", {"local_ids": ["A9"]}, format="json").status_code == 400
    assert api.post("/api/proceedings/HV/claims/order", {"local_ids": ["A1", "A1"]}, format="json").status_code == 400


def test_event_counts_per_claim_count_only_this_cases_events(api, case, user):
    a1, a2, _ = _claims(case)
    other = Proceeding.objects.create(label="Other", code="OT")
    for n in range(2):
        e = Event.objects.create(description=f"Event {n}", date_start=date(2025, 3, n + 1), created_by=user)
        EventLink.objects.create(event=e, proceeding=case)
        ClaimEvent.objects.create(claim=a1, event=e)
    stray = Event.objects.create(description="Elsewhere", date_start=date(2025, 4, 1), created_by=user)
    EventLink.objects.create(event=stray, proceeding=other)
    ClaimEvent.objects.create(claim=a2, event=stray)
    counts = {c["local_id"]: c["event_count"] for c in api.get("/api/proceedings/HV/claims").json()}
    assert counts == {"A1": 2, "A2": 0, "A3": 0}


# ------------------------------------------------------------------ people CSV


def _party(case, name, role, kind="person", **kw):
    party = Party.objects.create(name=name, kind=kind, **kw)
    ProceedingParty.objects.create(proceeding=case, party=party, role=role, side="ours")
    return party


def test_people_csv_round_trip_and_formula_safety(api, case):
    maria = _party(case, "Maria Chen", "plaintiff", short_name="Chen")
    ProceedingParty.objects.create(proceeding=case, party=maria, role="defendant_cc", side="ours")
    PartyIdentifier.objects.create(party=maria, kind="email", value="maria@example.test", is_contact=True)
    PartyIdentifier.objects.create(party=maria, kind="phone", value="+1 604 555 0100", is_contact=True)
    _party(case, "=HYPERLINK(\"http://x\")", "defendant", kind="organization")

    res = api.get("/api/proceedings/HV/people.csv")
    assert res.status_code == 200 and res["Content-Type"].startswith("text/csv")
    text = res.content.decode()
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["name", "kind", "short name", "roles", "emails", "phones"]
    by_name = {r[0]: r for r in rows[1:]}
    assert by_name["Maria Chen"] == ["Maria Chen", "Person", "Chen", "Plaintiff; Defendant by counterclaim",
                                     "maria@example.test", "'+1 604 555 0100"]
    # A cell a spreadsheet would run as a formula starts with an apostrophe.
    assert "'=HYPERLINK(\"http://x\")" in by_name

    # Re-importing the same file into the same case changes nothing: everyone matches by exact name.
    preview = api.post("/api/proceedings/HV/people/import", {"csv": text}, format="json").json()["rows"]
    assert {r["name"]: r["action"] for r in preview} == {"Maria Chen": "same", "=HYPERLINK(\"http://x\")": "same"}

    # Into a new case it creates nothing new: the same people are matched and get their roles there.
    Proceeding.objects.create(label="Second", code="SC")
    preview = api.post("/api/proceedings/SC/people/import", {"csv": text}, format="json").json()["rows"]
    assert {r["action"] for r in preview} == {"update"}
    assert Party.objects.count() == 2  # preview wrote nothing
    done = api.post("/api/proceedings/SC/people/import", {"csv": text, "apply": True}, format="json").json()
    assert (done["created"], done["updated"]) == (0, 2)
    assert Party.objects.count() == 2
    roles = set(ProceedingParty.objects.filter(proceeding__code="SC").values_list("party__name", "role", "side"))
    assert roles == {("Maria Chen", "plaintiff", "neutral"), ("Maria Chen", "defendant_cc", "neutral"),
                     ("=HYPERLINK(\"http://x\")", "defendant", "neutral")}
    assert maria.identifiers.filter(kind="phone").count() == 1  # the phone it already had is not added twice


def test_people_import_creates_new_people_and_reports_bad_rows(api, case):
    text = (
        "name,kind,short name,roles,emails,phones\r\n"
        "Dev Patel,Person,Patel,Defendant,dev@example.test,\r\n"
        "Calder Freight,Organization,,Defendant; Third party,,\r\n"
        "Nobody,Person,,,,\r\n"
        "Wit Ness,Person,,Witness (non-party),,\r\n"
        "Odd,Robot,,Plaintiff,,\r\n"
    )
    rows = api.post("/api/proceedings/HV/people/import", {"csv": text}, format="json").json()["rows"]
    assert [r["action"] for r in rows] == ["create", "create", "error", "error", "error"]
    done = api.post("/api/proceedings/HV/people/import", {"csv": text, "apply": True}, format="json").json()
    assert (done["created"], done["skipped"]) == (2, 3)
    dev = Party.objects.get(name="Dev Patel")
    assert (dev.kind, dev.short_name) == ("person", "Patel")
    assert list(dev.identifiers.values_list("kind", "value")) == [("email", "dev@example.test")]
    assert ProceedingParty.objects.filter(proceeding=case, party__name="Calder Freight").count() == 2
    assert api.post("/api/proceedings/HV/people/import", {"csv": ""}, format="json").status_code == 400
    assert api.post("/api/proceedings/HV/people/import", {"csv": "who\r\nx"}, format="json").status_code == 400


def test_unprotect_only_strips_the_apostrophe_an_export_adds():
    assert people_csv._unprotect("'=SUM(A1)") == "=SUM(A1)"
    assert people_csv._unprotect("'Tis the season") == "'Tis the season"


@pytest.mark.parametrize("text", [
    "Name,name,roles\nA,B,Plaintiff",
    "name,short_name,SHORT NAME,roles\nA,B,C,Plaintiff",
    'name,roles\n"Broken,Plaintiff\nNext,Defendant',
    "name,roles\nExample,Plaintiff,another value",
    "name,roles\nBlank\x00Name,Plaintiff",
])
def test_malformed_party_csv_does_not_silently_replace_or_drop_a_column(api, case, text):
    url = "/api/proceedings/HV/people/import"
    before = Party.objects.count()
    for apply in (False, True):
        result = api.post(url, {"csv": text, "apply": apply}, format="json")
        assert result.status_code == 400 and result.json()["detail"]
    assert Party.objects.count() == before


def test_a_longer_name_is_not_truncated_into_an_existing_person(api, case):
    existing = _party(case, "X" * 200, "plaintiff")
    text = "name,roles,emails\r" + "X" * 201 + ",Defendant,unexpected@example.test\r\"소나무, 주식회사\",Defendant,\r"
    url = "/api/proceedings/HV/people/import"
    preview = api.post(url, {"csv": text}, format="json")
    assert preview.status_code == 200, preview.content
    rows = preview.json()["rows"]
    assert [r["action"] for r in rows] == ["error", "create"]
    assert len(rows[0]["name"]) == 201
    done = api.post(url, {"csv": text, "apply": True}, format="json").json()
    assert done["rows"] == rows and done["created"] == done["skipped"] == 1
    assert not existing.identifiers.exists() and existing.roles.count() == 1


def test_contact_fields_and_kind_conflicts_need_review_before_attaching(api, case):
    _party(case, "Oak", "plaintiff", kind="organization")
    text = ("name,kind,roles,phones\nOak,Person,Defendant,00123\n"
            "One,,Plaintiff,no digits\nTwo,,Plaintiff," + "9" * 301 + "\n")
    rows = api.post("/api/proceedings/HV/people/import", {"csv": text}, format="json").json()["rows"]
    assert [r["action"] for r in rows] == ["error"] * 3
    assert all(row["notes"] for row in rows)


def test_people_csv_does_not_attach_a_contact_when_the_preview_is_stale(api, case):
    url = "/api/proceedings/HV/people/import"
    text = "name,roles,emails\nOne,Defendant,one@example.test\nTwo,Plaintiff,"
    preview = api.post(url, {"csv": text}, format="json").json()
    assert [r["action"] for r in preview["rows"]] == ["create", "create"]
    party = _party(case, "One", "plaintiff")
    stale = api.post(url, {"csv": text, "apply": True, "review_key": preview["review_key"]}, format="json")
    assert stale.status_code == 409 and stale.json()["detail"]
    assert not party.identifiers.exists() and not Party.objects.filter(name="Two").exists()
    fresh = api.post(url, {"csv": text}, format="json").json()
    applied = api.post(url, {"csv": text, "apply": True, "review_key": fresh["review_key"]}, format="json")
    assert applied.status_code == 200 and applied.json()["rows"] == fresh["rows"]
    assert party.identifiers.get().value == "one@example.test"
