import json

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument
from caseorg_core.citations.testing import make_source

from . import services
from .models import Authority, AuthorityPinpoint, PinpointUse

JUDGMENT = "[14] Silence on a request does not decide it.\n[15] A pending request remains open until decided."


@pytest.fixture
def copy(world):
    """An imported copy of an (invented) judgment, permitted in C1 only, with one anchored pinpoint."""
    client = world["client"]
    make_source(world["user"], world["C1"], "EV-9100", [(JUDGMENT, "embedded")])
    resp = client.post("/api/proceedings/C1/authorities", {
        "style_of_cause": "Okafor v. Lindqvist Holdings (synthetic)", "neutral_citation": "2020 BCCA 9902",
        "court": "Court of Appeal for British Columbia (synthetic)", "year": 2020, "jurisdiction": "British Columbia",
        "url": "https://example.invalid/never-fetched", "evidence_label": "EV-9100",
    }, format="json")
    assert resp.status_code == 201, resp.content
    authority = resp.json()
    start = JUDGMENT.index("A pending")
    anchor = client.post("/api/proceedings/C1/anchors",
                         {"label": "EV-9100", "version": 1, "page": 1, "start": start, "end": len(JUDGMENT)},
                         format="json").json()
    resp = client.post(f"/api/proceedings/C1/authorities/{authority['id']}/pinpoints", {
        "start": "15", "proposition": "Pending means pending until a decision is made.",
        "quote": "A pending request remains open until decided.", "anchor_id": anchor["id"],
    }, format="json")
    assert resp.status_code == 201, resp.content
    pin = resp.json()["pinpoints"][0]
    return {"authority": authority, "pin": pin, "anchor": anchor}


def test_seeded_authorities_pinned_to_arguments_and_claim(world):
    brief = world["client"].get("/api/proceedings/C1/claims/A12/brief").json()
    rows = {(a["authority"]["neutral_citation"], a["role"]) for a in brief["authorities"]}
    assert rows == {("2021 BCSC 9901", "supporting"), ("2021 BCSC 9901", "distinguishing"), ("2008 SCC 8", "limiting")}
    juman = next(a for a in brief["authorities"] if a["authority"]["neutral_citation"] == "2008 SCC 8")
    assert juman["pinpoint"]["label"] == "para. 27" and juman["argument"] is None and juman["claim"] == "A12"
    halvorsen = next(a for a in brief["authorities"] if a["role"] == "supporting")
    assert halvorsen["pinpoint"]["label"] == "paras. 14–16" and halvorsen["argument"]["side"] == "ours"
    # One pinpoint, two arguments, no second import.
    assert AuthorityPinpoint.objects.filter(authority__neutral_citation="2021 BCSC 9901").count() == 1


def test_list_search_and_where_used(world):
    client = world["client"]
    rows = client.get("/api/proceedings/C1/authorities?q=juman").json()
    assert [r["neutral_citation"] for r in rows] == ["2008 SCC 8"]
    assert rows[0]["use_count"] == 1
    # Proposition text is searchable too.
    assert [r["neutral_citation"] for r in client.get("/api/proceedings/C1/authorities?q=implied+undertaking").json()] \
        == ["2008 SCC 8"]
    # Uses are per proceeding: C2 has none of C1's.
    assert client.get("/api/proceedings/C2/authorities?q=juman").json()[0]["use_count"] == 0
    detail = client.get(f"/api/proceedings/C1/authorities/{rows[0]['id']}").json()
    assert detail["pinpoints"][0]["uses"][0]["claim"] == "A12"
    assert client.get(f"/api/proceedings/C2/authorities/{rows[0]['id']}").json()["pinpoints"][0]["uses"] == []


def test_duplicate_neutral_citation_is_409(world):
    resp = world["client"].post("/api/proceedings/C1/authorities",
                                {"style_of_cause": "Juman again", "neutral_citation": "2008 SCC 8"}, format="json")
    assert resp.status_code == 409


def test_imported_copy_and_anchored_quote_only_where_permitted(world, copy):
    client = world["client"]
    aid = copy["authority"]["id"]
    c1 = client.get(f"/api/proceedings/C1/authorities/{aid}").json()
    assert c1["copy"]["label"] == "EV-9100"
    assert c1["pinpoints"][0]["source"]["quote"] == "A pending request remains open until decided."
    assert c1["pinpoints"][0]["quote"]

    c2 = client.get(f"/api/proceedings/C2/authorities/{aid}").json()
    assert c2["copy"] is None and c2["copy_hidden"] is True
    pin = c2["pinpoints"][0]
    assert pin["source"] is None and pin["quote"] == "" and pin["source_hidden"] is True
    assert pin["proposition"], "the user's own words stay available"
    assert "EV-9100" not in json.dumps(c2) and "remains open" not in json.dumps(c2)

    # Search: the quotation counts in C1 only.
    c1_hits = services.search_provider(user=world["user"], proceeding=world["C1"], query="remains open",
                                       normalized="remains open", limit=10)
    c2_hits = services.search_provider(user=world["user"], proceeding=world["C2"], query="remains open",
                                       normalized="remains open", limit=10)
    assert [h["id"] for h in c1_hits] == [aid] and c2_hits == []
    assert client.get("/api/proceedings/C2/authorities?q=remains+open").json() == []
    api_hits = client.get("/api/proceedings/C2/search?q=remains open").json()
    assert not any(r["kind"] == "authority" for r in api_hits["results"])

    # Editing the anchored pinpoint from C2 would be blind: refused.
    resp = client.patch(f"/api/proceedings/C2/pinpoints/{copy['pin']['id']}", {"proposition": "x"}, format="json")
    assert resp.status_code == 403


def test_copy_and_anchor_must_be_permitted_and_match(world, copy):
    client = world["client"]
    # Not permitted in C2.
    resp = client.post("/api/proceedings/C2/authorities",
                       {"style_of_cause": "X v. Y", "evidence_label": "EV-9100"}, format="json")
    assert resp.status_code == 404
    # Anchor from a different item.
    make_source(world["user"], world["C1"], "EV-9101", [("Other text here", "embedded")])
    other = client.post("/api/proceedings/C1/anchors",
                        {"label": "EV-9101", "version": 1, "page": 1, "start": 0, "end": 10}, format="json").json()
    resp = client.post(f"/api/proceedings/C1/authorities/{copy['authority']['id']}/pinpoints",
                       {"start": "1", "proposition": "p", "anchor_id": other["id"]}, format="json")
    assert resp.status_code == 400
    # Anchor not visible in C2 → 404 (same as nonexistent).
    resp = client.post(f"/api/proceedings/C2/authorities/{copy['authority']['id']}/pinpoints",
                       {"start": "1", "proposition": "p", "anchor_id": copy["anchor"]["id"]}, format="json")
    assert resp.status_code == 404
    # The copy cannot be swapped out from under anchored pinpoints.
    resp = client.patch(f"/api/proceedings/C1/authorities/{copy['authority']['id']}", {"evidence_label": ""},
                        format="json")
    assert resp.status_code == 409


def test_attach_pinpoint_scoped_to_proceeding(world, copy):
    client = world["client"]
    pin = copy["pin"]["id"]
    c1_arg = Argument.objects.filter(proceeding=world["C1"]).first()
    # A C1 argument cannot receive a pinpoint through C2.
    assert client.post(f"/api/proceedings/C2/pinpoints/{pin}/uses", {"argument_id": c1_arg.id},
                       format="json").status_code == 404
    assert client.post(f"/api/proceedings/C2/pinpoints/{pin}/uses", {"claim": "A45"}, format="json").status_code == 404
    assert client.post(f"/api/proceedings/C1/pinpoints/{pin}/uses", {}, format="json").status_code == 400
    resp = client.post(f"/api/proceedings/C1/pinpoints/{pin}/uses",
                       {"argument_id": c1_arg.id, "role": "adverse", "note": "Answer this"}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["claim"] == c1_arg.claim.local_id
    assert client.post(f"/api/proceedings/C1/pinpoints/{pin}/uses", {"argument_id": c1_arg.id},
                       format="json").status_code == 409
    # Pinned in C2 to a C2 claim: C2 sees the use, without the C1-only quote.
    resp = client.post(f"/api/proceedings/C2/pinpoints/{pin}/uses", {"claim": "A8"}, format="json")
    assert resp.status_code == 201 and resp.json()["pinpoint"]["quote"] == ""
    # Deleting the pinpoint from C1 is refused while C2 uses it.
    assert client.delete(f"/api/proceedings/C1/pinpoints/{pin}").status_code == 409
    use_id = PinpointUse.objects.get(proceeding=world["C2"]).id
    assert client.delete(f"/api/proceedings/C1/pinpoint-uses/{use_id}").status_code == 404
    assert client.delete(f"/api/proceedings/C2/pinpoint-uses/{use_id}").status_code == 204


def test_pinpoint_labels():
    a = Authority(style_of_cause="A v. B", neutral_citation="2001 X 1")
    assert AuthorityPinpoint(authority=a, kind="para", start="27").label == "para. 27"
    assert AuthorityPinpoint(authority=a, kind="para", start="27", end="35").label == "paras. 27–35"
    assert AuthorityPinpoint(authority=a, kind="page", start="12").label == "p. 12"
    assert a.citation == "A v. B, 2001 X 1"


# ------------------------------------------------------------------ CanLII fields, case notes


def test_canlii_fields_round_trip_and_links(world):
    client = world["client"]
    resp = client.post("/api/proceedings/C1/authorities", {
        "style_of_cause": "Doe v. Roe (synthetic)", "neutral_citation": "2020 ONCA 9123", "source": "canlii",
        "canlii_db": "ONCA", "canlii_case_id": "2020onca9123", "decision_date": "2020-02-03",
        "docket_number": "C12345", "language": "en", "year": 2020,
    }, format="json")
    assert resp.status_code == 201, resp.content
    a = resp.json()
    assert a["canlii_db"] == "onca" and a["decision_date"] == "2020-02-03" and a["source"] == "canlii"
    assert a["canlii_url"] == "https://www.canlii.org/en/on/onca/doc/2020/2020onca9123/2020onca9123.html"
    assert a["canlii_url_derived"] is True
    assert a["canlii_search_url"] == "https://www.canlii.org/en/#search/text=2020%20ONCA%209123"
    assert a["case_notes"] == []
    # A pasted CanLII address wins and is not "derived"; a non-CanLII url is never offered as the CanLII link.
    pasted = "https://www.canlii.org/en/on/onca/doc/2020/2020onca9123/2020onca9123.html#par4"
    a = client.patch(f"/api/proceedings/C1/authorities/{a['id']}", {"url": pasted}, format="json").json()
    assert a["canlii_url"] == pasted and a["canlii_url_derived"] is False
    a = client.patch(f"/api/proceedings/C1/authorities/{a['id']}", {"url": "https://example.ca/non-canlii"},
                     format="json").json()
    assert a["canlii_url"].startswith("https://www.canlii.org/") and a["canlii_url_derived"] is True
    assert client.patch(f"/api/proceedings/C1/authorities/{a['id']}", {"url": "javascript:alert(1)"},
                        format="json").status_code == 400
    assert client.patch(f"/api/proceedings/C1/authorities/{a['id']}", {"language": "de"},
                        format="json").status_code == 400
    assert client.patch(f"/api/proceedings/C1/authorities/{a['id']}", {"source": "web"},
                        format="json").status_code == 400
    rows = client.get("/api/proceedings/C1/authorities?q=C12345").json()
    assert [r["id"] for r in rows] == [a["id"]] and rows[0]["case_note_count"] == 0


def test_duplicates_are_409_with_existing_id(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    resp = client.post("/api/proceedings/C1/authorities",
                       {"style_of_cause": "Juman again", "neutral_citation": "2008 scc 8"}, format="json")
    assert resp.status_code == 409 and resp.json()["existing_id"] == juman.id
    first = client.post("/api/proceedings/C1/authorities", {
        "style_of_cause": "First (synthetic)", "canlii_db": "onsc", "canlii_case_id": "2010canlii99901",
    }, format="json").json()
    resp = client.post("/api/proceedings/C2/authorities", {
        "style_of_cause": "Second (synthetic)", "canlii_db": "onsc", "canlii_case_id": "2010CanLII99901",
    }, format="json")
    assert resp.status_code == 409 and resp.json()["existing_id"] == first["id"]
    # Patching another authority onto an existing citation is refused the same way; re-saving itself is fine.
    resp = client.patch(f"/api/proceedings/C1/authorities/{first['id']}", {"neutral_citation": "2008 SCC 8"},
                        format="json")
    assert resp.status_code == 409 and resp.json()["existing_id"] == juman.id
    assert client.patch(f"/api/proceedings/C1/authorities/{juman.id}", {"neutral_citation": "2008 SCC 8"},
                        format="json").status_code == 200


def test_parse_reference_endpoint(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    out = client.post("/api/proceedings/C1/authorities/parse-reference", {"text": "Juman v. Doucette, 2008 SCC 8"},
                      format="json").json()
    assert out["kind"] == "neutral_citation" and out["url_derived"] is True
    assert out["existing"]["id"] == juman.id and "canlii_url" in out["existing"]
    out = client.post("/api/proceedings/C1/authorities/parse-reference", {"text": "2031 ONCA 1"}, format="json").json()
    assert out["existing"] is None
    for junk in ("javascript:alert(1)", "\x01 ]]] ((( \u202e", "9" * 2000):
        resp = client.post("/api/proceedings/C1/authorities/parse-reference", {"text": junk}, format="json")
        assert resp.status_code == 200 and resp.json()["kind"] == "unknown"
    # NUL characters are refused by the serializer, not a crash.
    assert client.post("/api/proceedings/C1/authorities/parse-reference", {"text": "a\x00b"},
                       format="json").status_code == 400
    assert client.post("/api/proceedings/C1/authorities/parse-reference", {"text": "  "},
                       format="json").status_code == 400
    assert client.post("/api/proceedings/C1/authorities/parse-reference", {"text": "x" * 2001},
                       format="json").status_code == 400


def test_case_notes_stay_in_their_proceeding(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    resp = client.post(f"/api/proceedings/C1/authorities/{juman.id}/case-notes",
                       {"body": "Zanzibarstrategy: use against the undertaking point"}, format="json")
    assert resp.status_code == 201, resp.content
    note = resp.json()["case_notes"][0]
    assert note["author"] == "tester" and note["body"].startswith("Zanzibarstrategy")
    assert set(note) == {"id", "body", "author", "created_at", "updated_at"}
    assert client.post(f"/api/proceedings/C1/authorities/{juman.id}/case-notes", {"body": ""},
                       format="json").status_code == 400

    # C1 sees it in detail, counts and search.
    assert [r["id"] for r in client.get("/api/proceedings/C1/authorities?q=zanzibarstrategy").json()] == [juman.id]
    c1_row = next(r for r in client.get("/api/proceedings/C1/authorities").json() if r["id"] == juman.id)
    assert c1_row["case_note_count"] == 1
    assert [h["id"] for h in services.search_provider(user=world["user"], proceeding=world["C1"],
            query="zanzibarstrategy", normalized="zanzibarstrategy", limit=10)] == [juman.id]

    # C2 sees none of it.
    c2 = client.get(f"/api/proceedings/C2/authorities/{juman.id}").json()
    assert c2["case_notes"] == [] and "Zanzibar" not in json.dumps(c2)
    assert client.get("/api/proceedings/C2/authorities?q=zanzibarstrategy").json() == []
    c2_row = next(r for r in client.get("/api/proceedings/C2/authorities").json() if r["id"] == juman.id)
    assert c2_row["case_note_count"] == 0
    assert services.search_provider(user=world["user"], proceeding=world["C2"], query="zanzibarstrategy",
                                    normalized="zanzibarstrategy", limit=10) == []

    # C1's note cannot be edited or deleted through C2.
    assert client.patch(f"/api/proceedings/C2/authority-notes/{note['id']}", {"body": "x"},
                        format="json").status_code == 404
    assert client.delete(f"/api/proceedings/C2/authority-notes/{note['id']}").status_code == 404
    resp = client.patch(f"/api/proceedings/C1/authority-notes/{note['id']}", {"body": "Revised"}, format="json")
    assert resp.status_code == 200 and resp.json()["case_notes"][0]["body"] == "Revised"
    resp = client.delete(f"/api/proceedings/C1/authority-notes/{note['id']}")
    assert resp.status_code == 200 and resp.json()["case_notes"] == []
    # General notes are still shared.
    assert client.get(f"/api/proceedings/C2/authorities/{juman.id}").json()["notes"] == juman.notes


def test_authority_url_rejects_non_http_schemes(world):
    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    for bad in ("javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)", "ftp://x.test/a"):
        resp = client.post("/api/proceedings/C1/authorities", {
            "style_of_cause": "Bad URL Case", "url": bad,
        }, format="json")
        assert resp.status_code == 400, (bad, resp.status_code, resp.content)
        resp = client.patch(f"/api/proceedings/C1/authorities/{juman.id}", {"url": bad}, format="json")
        assert resp.status_code == 400, (bad, resp.status_code, resp.content)
    # Valid https URL and blank are accepted.
    assert client.patch(f"/api/proceedings/C1/authorities/{juman.id}", {"url": "https://example.ca/case"},
                        format="json").status_code == 200
    assert client.patch(f"/api/proceedings/C1/authorities/{juman.id}", {"url": ""},
                        format="json").status_code == 200


def test_list_authorities_include_notes_false_hides_notes_from_ai_search(world):
    from caseorg_core.ai.services.tools import dispatch_tool

    client = world["client"]
    juman = Authority.objects.get(neutral_citation="2008 SCC 8")
    juman.notes = "SecretGeneralTokenXYZ"
    juman.save()
    client.post(f"/api/proceedings/C1/authorities/{juman.id}/case-notes",
                {"body": "SecretCaseTokenQRS"}, format="json")
    # Human search still finds both.
    assert [r["id"] for r in services.list_authorities(world["C1"], "SecretGeneralTokenXYZ")] == [juman.id]
    assert [r["id"] for r in services.list_authorities(world["C1"], "SecretCaseTokenQRS")] == [juman.id]
    # AI tool search must not match either general or case notes.
    for tok in ("SecretGeneralTokenXYZ", "SecretCaseTokenQRS"):
        res = dispatch_tool("list_authority_pinpoints", {"query": tok}, user=world["user"],
                            proceeding=world["C1"], destination="hosted_ai")
        assert res["count"] == 0, (tok, res)
