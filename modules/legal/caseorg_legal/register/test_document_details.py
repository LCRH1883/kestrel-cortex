"""Registering documents: custom types, filers, dates, titles, service and list order."""

import pytest

from caseorg_core.cases.models import ClaimIssue, Party, ProceedingParty
from caseorg_core.cases.parties import role_group
from caseorg_legal.register.models import DocumentFamily

from .tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401 - pytest fixtures

COURT = "court_documents"


@pytest.mark.django_db
def test_create_custom_document_type_and_register_document(api_client, two_proceedings):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings

    # Validation checks
    bad_name = api_client.post(
        "/api/document-types",
        {"name": "   ", "doc_class": "evidence"},
        format="json",
    )
    assert bad_name.status_code == 400

    bad_class = api_client.post(
        "/api/document-types",
        {"name": "Custom Form", "doc_class": "nonexistent_class"},
        format="json",
    )
    assert bad_class.status_code == 400

    # Create custom document type (code omitted -> auto-slugified)
    create_res = api_client.post(
        "/api/document-types",
        {
            "name": "Notice of Expert Report",
            "doc_class": "evidence",
            "form_number": "99.1",
            "rule_reference": "Rule 11-6",
            "aliases": ["Expert Notice", "Rule 11-6 Notice"],
        },
        format="json",
    )
    assert create_res.status_code == 201, create_res.content
    dt = create_res.json()
    assert dt["code"] == "notice_of_expert_report"
    assert dt["home_class"] == 3
    assert dt["doc_class"] == "evidence"
    assert dt["form_number"] == "99.1"
    assert dt["default_route"] == "Rule 11-6"
    assert dt["aliases"] == ["Expert Notice", "Rule 11-6 Notice"]
    assert dt["is_custom"] is True

    # Register a document using the new custom document type
    fam_res = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {
            "doc_type_code": dt["code"],
            "display_label": "Plaintiff's Structural Engineering Expert Notice",
            "party_id": pp_a.id,
        },
        format="json",
    )
    assert fam_res.status_code == 201, fam_res.content
    assert fam_res.json()["doc_type"]["code"] == dt["code"]


@pytest.mark.django_db
def test_document_filers_keep_whole_sides_and_named_subsets_distinct(api_client, two_proceedings):
    case, other, plaintiff, bob, carol = two_proceedings
    for party in (bob, carol):
        party.side = ProceedingParty.Side.OPPOSING
        party.save(update_fields=["side"])
    defendants = role_group(case, ProceedingParty.Role.DEFENDANT)
    other_plaintiffs = role_group(other, ProceedingParty.Role.PLAINTIFF)
    base = f"/api/proceedings/{case.code}/documents"
    timeline = f"/api/proceedings/{case.code}/court-timeline"

    def file_document(label, **selection):
        response = api_client.post(base, {
            "display_label": label, "doc_type_code": "response_civil_claim", "meaningful_date": "2026-01-02", **selection,
        }, format="json")
        assert response.status_code == 201, response.content
        return response.json()

    joint = file_document("Joint filing", party_ids=[bob.id, carol.id, bob.id], group_ids=[])
    collective = file_document("Collective filing", party_ids=[], group_ids=[defendants.id])
    single = file_document("Original single-party filing", party_id=plaintiff.id)
    assert joint["filed_by"] == collective["filed_by"] == "other"
    assert {p["id"] for p in joint["filers"]["parties"]} == {bob.id, carol.id}
    assert joint["party"] is None
    assert joint["filers"]["groups"] == []
    assert joint["events"][0]["actor_label"] == "Bob, Carol"
    assert [g["id"] for g in collective["filers"]["groups"]] == [defendants.id]
    assert single["filers"]["parties"] == [single["party"]]

    def register_ids(query):
        response = api_client.get(f"{base}?auto_sync=0&{query}")
        return {row["id"] for row in response.json()["items"]}

    assert register_ids(f"party={bob.id}") == {joint["id"], collective["id"]}
    assert register_ids(f"party_group={defendants.id}") == {joint["id"], collective["id"]}
    assert register_ids(f"party={bob.id}&party={plaintiff.id}") == {joint["id"], collective["id"], single["id"]}
    assert register_ids("q=Carol") == {joint["id"]}
    events = api_client.get(f"{timeline}?auto_sync=0&party_group={defendants.id}").json()["items"]
    assert {row["family_id"] for row in events} == {joint["id"], collective["id"]}

    later = ProceedingParty.objects.create(
        proceeding=case, party=Party.objects.create(name="Later Defendant"), role=ProceedingParty.Role.DEFENDANT,
    )
    assert register_ids(f"party={later.id}") == {collective["id"]}

    detail = f"{base}/{joint['id']}"
    rejected = api_client.patch(detail, {"party_ids": [plaintiff.id], "group_ids": [other_plaintiffs.id]}, format="json")
    assert rejected.status_code == 400
    assert api_client.get(detail).json()["filers"] == joint["filers"]
    update = api_client.patch(detail, {"party_ids": [plaintiff.id], "group_ids": [defendants.id]}, format="json")
    assert update.status_code == 200
    assert [p["id"] for p in update.json()["filers"]["parties"]] == [plaintiff.id]
    assert [g["id"] for g in update.json()["filers"]["groups"]] == [defendants.id]
    old_client = api_client.patch(detail, {"party_id": bob.id}, format="json")
    assert old_client.json()["filers"] == {"parties": [old_client.json()["party"]], "groups": []}
    clear = api_client.patch(detail, {"party_ids": [], "group_ids": []}, format="json")
    assert clear.json()["filers"] == {"parties": [], "groups": []}


@pytest.mark.django_db
def test_register_write_flows_label_fallback_dates_status_as_of_and_search(
    api_client, api_user, two_proceedings
):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    base = f"/api/proceedings/{p1.code}/documents"
    _make_evidence(api_user, p1, "EV-7001", "Original synthetic claim", area=COURT)
    _make_evidence(api_user, p1, "EV-7002", "Amended synthetic claim", area=COURT)
    _make_evidence(api_user, p1, "EV-7003", "Stamped synthetic copy", area=COURT)

    # Paper-only with no working label falls back to the official title, then the type name.
    res = api_client.post(base, {"doc_type_code": "nocc", "official_title": "Official NOCC"}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["display_label"] == "Official NOCC"
    res = api_client.post(base, {"doc_type_code": "nocc", "is_paper_only": True}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["display_label"] == DocumentFamily.objects.get(id=res.json()["id"]).doc_type.name

    # A date kind without a date is stored as "unknown" (no "Filed" on an undated version).
    res = api_client.post(
        base,
        {"doc_type_code": "nocc", "display_label": "Undated", "date_kind": "filed", "meaningful_date": None},
        format="json",
    )
    assert res.json()["versions"][0]["date_kind"] == "unknown"

    # Invalid status is rejected rather than stored.
    bad = api_client.post(base, {"doc_type_code": "nocc", "display_label": "X", "status": "bogus"}, format="json")
    assert bad.status_code == 400

    fam = api_client.post(
        base,
        {
            "doc_type_code": "nocc",
            "display_label": "Synthetic NOCC",
            "party_id": pp_a.id,
            "evidence_label": "EV-7001",
            "meaningful_date": "2025-01-10",
            "date_kind": "filed",
        },
        format="json",
    ).json()
    vurl = f"{base}/{fam['id']}/versions"
    assert api_client.post(
        vurl,
        {"role": "amended", "evidence_label": "EV-7002", "meaningful_date": "2025-03-01", "date_kind": "filed"},
        format="json",
    ).status_code == 201
    # A later-dated stamped copy must not displace the amended version as of a later date.
    assert api_client.post(
        vurl,
        {
            "role": "stamped_copy",
            "evidence_label": "EV-7003",
            "meaningful_date": "2025-03-05",
            "date_kind": "filed",
            "make_current": False,
        },
        format="json",
    ).status_code == 201
    # An explicit non-default status choice (draft) is honoured on a paper supplement.
    detail = api_client.post(
        vurl, {"role": "supplement", "status": "draft", "make_current": False}, format="json"
    ).json()
    supplement = next(v for v in detail["versions"] if v["role"] == "supplement")
    assert supplement["status"] == "draft"
    assert supplement["date_kind"] == "unknown"

    rows = api_client.get(f"{base}?as_of=2025-03-10&auto_sync=0").json()["items"]
    row = next(r for r in rows if r["id"] == fam["id"])

    assert row["current_version"]["evidence"]["label"] == "EV-7002"  # a court file is used as it is

    # Search finds the family by an EV-label of an earlier (non-current) version.
    found = api_client.get(f"{base}?q=EV-7001&auto_sync=0").json()["items"]
    assert [r["id"] for r in found] == [fam["id"]]

    # A court-timeline event linked to a document and a claim is filterable by that claim.
    claim = ClaimIssue.objects.create(proceeding=p1, local_id="A9", title="Synthetic claim", advanced_by=pp_a)
    ev = api_client.post(
        f"/api/proceedings/{p1.code}/court-timeline",
        {"event_kind": "heard", "event_date": "2025-04-01", "family_id": fam["id"], "claim_local_id": "A9"},
        format="json",
    )
    assert ev.status_code == 201, ev.content
    tl = api_client.get(f"/api/proceedings/{p1.code}/court-timeline?claim=A9&auto_sync=0").json()["items"]
    assert [i["id"] for i in tl] == [ev.json()["id"]]
    assert tl[0]["family_id"] == fam["id"] and tl[0]["claim"]["id"] == claim.id


@pytest.mark.django_db
def test_amended_title_wording():
    from .services import amended_title

    assert amended_title("Response to Civil Claim") == "Amended Response to Civil Claim"
    assert amended_title("Amended Response to Civil Claim") == "Further Amended Response to Civil Claim"
    assert amended_title("Further Amended Notice") == "Further Amended Notice"


@pytest.mark.django_db
def test_current_amended_version_retitles_the_document(api_client, two_proceedings):
    p1, _p2, pp_a, _pp_b, _pp_c = two_proceedings
    fam = api_client.post(
        f"/api/proceedings/{p1.code}/documents",
        {"doc_type_code": "response_civil_claim", "display_label": "Response to Civil Claim",
         "official_title": "Response to Civil Claim", "party_id": pp_a.id},
        format="json",
    ).json()
    url = f"/api/proceedings/{p1.code}/documents/{fam['id']}/versions"

    # A proposed draft never renames the document.
    draft = api_client.post(url, {"role": "proposed", "display_label": "Amended Response to Civil Claim"}, format="json")
    assert draft.status_code == 201, draft.content
    assert draft.json()["display_label"] == "Response to Civil Claim"

    res = api_client.post(url, {"role": "amended", "display_label": "Amended Response to Civil Claim"}, format="json")
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["display_label"] == "Amended Response to Civil Claim"
    assert body["official_title"] == "Amended Response to Civil Claim"

    # The user may choose a different title.
    res = api_client.post(url, {"role": "amended", "display_label": "Response (second amendment)"}, format="json")
    assert res.json()["display_label"] == "Response (second amendment)"


@pytest.mark.django_db
def test_edit_version_details_and_service_events(api_client, two_proceedings):
    p1, _p2, pp_a, pp_b, _pp_c = two_proceedings
    base = f"/api/proceedings/{p1.code}/documents"
    fam = api_client.post(base, {"doc_type_code": "response_civil_claim", "display_label": "Response",
                                 "party_id": pp_a.id}, format="json").json()
    v1 = fam["versions"][0]

    res = api_client.patch(f"{base}/{fam['id']}/versions/{v1['id']}",
                           {"meaningful_date": "2026-03-02", "date_kind": "filed", "summary": "Filed at registry"},
                           format="json")
    assert res.status_code == 200, res.content
    v = res.json()["versions"][0]
    assert (v["meaningful_date"], v["date_kind"], v["summary"]) == ("2026-03-02", "filed", "Filed at registry")

    # Service of the original (v1), then corrected: date, method and who was served.
    ev = api_client.post(f"{base}/{fam['id']}/events", {
        "event_kind": "served", "event_date": "2026-03-03", "family_version_id": v1["id"],
        "recipients": [{"party_id": pp_b.id, "method": "email"}],
    }, format="json").json()["events"][0]
    res = api_client.patch(f"{base}/{fam['id']}/events/{ev['id']}", {
        "event_date": "2026-03-04",
        "recipients": [{"party_id": pp_b.id, "method": "mail", "served_on": "2026-03-04"}],
    }, format="json")
    assert res.status_code == 200, res.content
    edited = res.json()["events"][0]
    assert edited["event_date"] == "2026-03-04"
    assert edited["family_version_id"] == v1["id"]
    assert [(r["method"], r["served_on"]) for r in edited["recipients"]] == [("mail", "2026-03-04")]

    res = api_client.delete(f"{base}/{fam['id']}/events/{ev['id']}")
    assert res.status_code == 200
    assert res.json()["events"] == []

    # Another proceeding cannot edit this document.
    other = api_client.patch(f"/api/proceedings/{_p2.code}/documents/{fam['id']}/versions/{v1['id']}",
                             {"summary": "x"}, format="json")
    assert other.status_code == 404


def test_register_newest_first_with_undated_last(api_client, two_proceedings):
    url = f"/api/proceedings/{two_proceedings[0].code}/documents"
    ids = []
    for index, date in enumerate([None, "2025-05-10", "2025-05-10", "2025-04-01"]):
        data = {"doc_type_code": "other_unclassified", "display_label": f"Paper {index}", "is_paper_only": True}
        if date:
            data.update(meaningful_date=date, date_kind="filed")
        response = api_client.post(url, data, format="json")
        assert response.status_code == 201, response.content
        ids.append(response.json()["id"])
    items = api_client.get(url).json()["items"]
    assert [row["id"] for row in items] == [ids[2], ids[1], ids[3], ids[0]]
