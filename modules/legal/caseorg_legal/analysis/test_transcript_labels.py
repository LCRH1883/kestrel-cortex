"""Labels in the analysis and the exports name a transcript passage by page and line, not by its place in the file."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.chronology.models import Event
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.tasks.services import infer_source_fields
from caseorg_core.transcripts import places
from caseorg_core.transcripts.test_transcripts import T, client, three, user  # noqa: F401 (fixtures)
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.people.statements import Statements

from .models import FactualProposition, Incident, IncidentEvent, PatternHypothesis, PatternMember
from .services import (
    export_render, fact_chronology, gaps, incident_find, incidents, inferences, patterns, projection, reasoning_flags, report_render, snapshots, suggestion_accept,
    suggestion_rules, suggestions,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def cited(client, three):
    """Two dated events and one link to a claim, all on 45:4–45:5 (the second page of the file)."""
    made = client.post(f"{T}/{three['id']}/anchor", {"range": "45:4–45:5"}, format="json").json()
    for n in (1, 2):
        resp = client.post("/api/proceedings/C1/events", {
            "description": f"Delivery promised {n}", "precision": "day", "date_start": f"2026-06-0{n}",
            "source": {"anchor_id": made["anchor_id"], "source_text": "", "wording": made["wording"]},
        }, format="json")
        assert resp.status_code == 201, resp.content
    proceeding = Proceeding.objects.get(code="C1")
    ClaimIssue.objects.create(proceeding=proceeding, local_id="TZ1", title="Late delivery (test)")
    resp = client.post("/api/proceedings/C1/evidence-uses",
                       {"claim": "TZ1", "anchor_id": made["anchor_id"], "direction": "supports"}, format="json")
    assert resp.status_code == 201, resp.content
    return {"p": proceeding, "where": made["cite"], "file": three["evidence_label"], "anchor": made["anchor_id"],
            "user": get_user_model().objects.get(username="tester"), "use": resp.json()["id"]}


def fresh(cited) -> Anchor:
    return Anchor.objects.get(id=cited["anchor"])


def test_the_helpers_agree(cited):
    named = f"{cited['file']} {cited['where']}"
    assert reasoning_flags.anchor_label(fresh(cited)) == named
    assert suggestion_accept._locator(fresh(cited)) == named
    assert suggestion_rules._locator(fresh(cited)) == named
    assert gaps._pages(fresh(cited)) == cited["where"]
    assert inferences.use_label(EvidenceUse.objects.get(id=cited["use"])) == f"{named} · supports"


def test_a_suggestion_names_the_lines(cited):
    ctx = suggestions.ReadContext(cited["p"], cited["user"])
    assert ctx.thing(f"anchor:{cited['anchor']}")[0] == f"{cited['file']} {cited['where']}"
    row = next(c for c in suggestion_rules.shared_passage(cited["p"]) if cited["file"] in c["rationale"])
    assert f"({cited['file']} {cited['where']})" in row["rationale"]


def test_the_map_names_the_lines(cited):
    proj = projection.build(cited["p"])
    label = projection.node_payload(proj, f"anchor:{cited['anchor']}")["label"]
    assert label == f"{cited['file']} v1 {cited['where']}"


def test_the_map_shows_the_words_without_the_files_line_numbers(cited):
    saved = fresh(cited).quote
    assert "   5   " in saved
    proj = projection.build(cited["p"])
    shown = projection.node_payload(proj, f"anchor:{cited['anchor']}")["sublabel"]
    assert shown and " 5 " not in shown and shown.rstrip("…") in " ".join(places.shown(fresh(cited)).split())
    sources = [s for e in proj.edges for s in projection.edge_payload(proj, e).get("sources", []) if s["anchor_id"] == cited["anchor"]]
    assert sources and all(s["quote"] == saved and s["words"] == places.shown(fresh(cited)) for s in sources)


def test_the_proof_map_shows_the_words_without_the_files_line_numbers(cited, client):
    claim = ClaimIssue.objects.get(local_id="TZ1")
    prop = FactualProposition.objects.create(proceeding=cited["p"], local_id="P91", text="It came late (test).",
                                             created_by=cited["user"])
    resp = client.post("/api/proceedings/C1/analysis/inferences", {
        "conclusion": {"kind": "claim", "id": claim.id}, "reasoning": "Made-up reasoning.",
        "groups": [{"premises": [{"kind": "prop", "id": prop.id}]}],
        "sources": [{"anchor_id": cited["anchor"], "direction": "supports"}]}, format="json")
    assert resp.status_code == 201, resp.content
    nodes = client.get("/api/proceedings/C1/analysis/proof?claim=TZ1").json()["nodes"]
    shown = next(n for n in nodes if n["id"] == f"anchor:{cited['anchor']}")["sublabel"]
    assert " 5 " not in shown and shown.rstrip("…") in " ".join(places.shown(fresh(cited)).split())


def test_an_export_freezes_and_prints_the_lines(cited):
    data, _ = snapshots.build(cited["p"], cited["user"], {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    src = next(s for s in data["sources"] if s["evidence_label"] == cited["file"])
    assert src["locator_label"] == cited["where"]
    assert export_render._version_location(src) == f"v1 · {cited['where']}"
    assert report_render.pages_text(src) == cited["where"]


def test_an_event_shows_the_words_and_an_export_keeps_the_quotation(cited, client):
    saved, words = fresh(cited).quote, places.shown(fresh(cited))
    event = Event.objects.get(description="Delivery promised 1")
    source = client.get(f"/api/proceedings/C1/events/{event.id}").json()["accounts"][0]["source"]
    assert (source["quote"], source["words"]) == (saved, words) and saved != words
    data, _ = snapshots.build(cited["p"], cited["user"], {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    assert '"words"' not in json.dumps(data, default=str)
    assert next(s for s in data["sources"] if s["evidence_label"] == cited["file"])["quote"] == saved


def test_the_timelines_pending_accounts_show_the_words(cited):
    anchors = [fresh(cited), fresh(cited)]
    members = [{"id": f"S-{n}", "anchor": a, "source": {"quote": a.quote[:500]}} for n, a in enumerate(anchors)]
    with CaptureQueriesContext(connection) as one:
        fact_chronology._add_words(members[:1])
    for a in anchors:
        a.__dict__.pop(places._KEPT, None)
    with CaptureQueriesContext(connection) as two:
        fact_chronology._add_words(members)
    assert len(one) == len(two)
    assert [m["source"] for m in members] == [
        {"quote": fresh(cited).quote[:500], "words": places.shown(fresh(cited))[:500], "words_truncated": False}] * 2


def test_incidents_and_patterns_name_the_lines(cited):
    first, second = Event.objects.filter(description__startswith="Delivery promised").order_by("id")
    made = []
    for n, event in ((1, first), (2, second)):
        inc = Incident.objects.create(proceeding=cited["p"], local_id=f"INC-9{n}", label=f"Delivery {n}",
                                      created_by=cited["user"])
        IncidentEvent.objects.create(incident=inc, event=event)
        made.append(inc)
    ws = incidents.workspace(made[0])
    assert [s["where"] for s in ws.sources()] == [cited["where"]]
    row = incident_find.find(cited["p"], "INC-91", "common")["results"][0]
    assert row["shared"][0]["pages"] == cited["where"]
    assert row["why"] == [f"Shares source {cited['file']} {cited['where']}"]

    pattern = PatternHypothesis.objects.create(proceeding=cited["p"], local_id="PH-91", created_by=cited["user"])
    member = PatternMember.objects.create(pattern=pattern, event=first, anchor=fresh(cited), created_by=cited["user"])
    context = patterns.Context(cited["p"], [pattern])
    assert context.source(context.members[pattern.id][0])["label"] == f"{cited['file']} {cited['where']}"
    assert member.pk


def test_a_task_and_a_persons_statement_name_the_lines(cited, client):
    made = infer_source_fields(cited["p"], {"anchor_id": cited["anchor"]}, user=cited["user"])
    assert made["source_label"] == f"{cited['file']} {cited['where']}"
    found = Statements(type("Records", (), {"base": "/c/C1"}))
    account = Event.objects.filter(description="Delivery promised 1").get().accounts.get()
    found.add_account(1, account, fresh(cited))
    assert found.of(1)[0]["label"] == f"{cited['file']}, {cited['where']}"


def test_a_pdf_passage_keeps_its_page(cited):
    anchor = Anchor(version=DocumentVersion(kind="pdf"), kind="text", page_start=3, page_end=4)
    assert (reasoning_flags._pages(anchor), gaps._pages(anchor), suggestions._pages(anchor)) == (
        "pp. 3–4", "pp. 3–4", " pp. 3–4")


def test_every_screen_gets_the_words_and_the_quotation_stays(cited, client, three):
    saved, words = fresh(cited).quote, places.shown(fresh(cited))
    assert saved != words
    base, file = "/api/proceedings/C1", cited["file"]
    assert client.post(f"{base}/evidence/{file}/versions/1/comments",
                       {"body": "Check this (test)", "anchor_id": cited["anchor"]}, format="json").status_code == 201
    assert client.post(f"{base}/evidence-flags", {"label": file, "anchor_id": cited["anchor"], "importance": "critical"},
                       format="json").status_code == 204
    event = Event.objects.get(description="Delivery promised 1")
    inc = Incident.objects.create(proceeding=cited["p"], local_id="INC-93", label="Delivery", created_by=cited["user"])
    IncidentEvent.objects.create(incident=inc, event=event)
    rows = [
        client.get(f"{base}/anchors/{cited['anchor']}").json(),
        client.get(f"{base}/evidence/{file}/versions/1/comments").json()[0]["anchor"],
        client.get(f"{base}/evidence-flags?label={file}").json()["results"][0],
        incidents.workspace(inc).sources()[0],
    ]
    assert [(r["quote"], r["words"]) for r in rows] == [(saved, words)] * 4
    cites = client.get(f"{base}/testimony/{three['id']}/links").json()[0]
    assert " ".join(cites["words"].split()) == " ".join(words.split())


def test_a_list_of_comments_and_flags_takes_a_fixed_number_of_queries(cited, client, three):
    base, file = "/api/proceedings/C1", cited["file"]

    def add(anchor_id):
        client.post(f"{base}/evidence/{file}/versions/1/comments", {"body": "Test", "anchor_id": anchor_id}, format="json")
        client.post(f"{base}/evidence-flags", {"label": file, "anchor_id": anchor_id, "importance": "critical"}, format="json")

    def asked(url, rows):
        with CaptureQueriesContext(connection) as seen:
            body = client.get(url).json()
        found = body["results"] if isinstance(body, dict) else body
        assert len(found) == rows and all((r.get("anchor") or r)["words"] for r in found)
        return len(seen)

    urls = (f"{base}/evidence/{file}/versions/1/comments", f"{base}/evidence-flags?label={file}")
    add(cited["anchor"])
    few = [asked(url, 1) for url in urls]
    for span in ("45:6", "45:9–46:2", "46:3"):
        add(client.post(f"{T}/{three['id']}/anchor", {"range": span}, format="json").json()["anchor_id"])
    assert [asked(url, 4) for url in urls] == few


def test_a_transcripts_cites_and_a_linked_cases_uses_take_a_fixed_number_of_queries(cited, client, three):
    assert client.post("/api/proceedings/C3/linked-cases", {"code": "C1"}, format="json").status_code == 201
    sent = client.post("/api/proceedings/C1/evidence-to-linked-case", {"case": "C3", "labels": [cited["file"]]}, format="json")
    there = sent.json()["sent"][0]["to_label"]
    cites = f"/api/proceedings/C1/testimony/{three['id']}/links"
    panel = f"/api/proceedings/C3/evidence/{there}/linked-cases"

    def asked(url, pick):
        with CaptureQueriesContext(connection) as seen:
            found = pick(client.get(url).json())
        assert found and all(r["words"] for r in found)
        return len(seen), len(found)

    def both():
        return (asked(cites, lambda body: body),
                asked(panel, lambda body: next(r for r in body if r["case"]["code"] == "C1")["uses"]))

    few = both()
    for span in ("45:6", "45:9–46:2", "46:3"):
        anchor = client.post(f"{T}/{three['id']}/anchor", {"range": span}, format="json").json()["anchor_id"]
        assert client.post("/api/proceedings/C1/evidence-uses", {"claim": "TZ1", "anchor_id": anchor, "direction": "supports"},
                           format="json").status_code == 201
    assert both() == tuple((queries, rows + 3) for queries, rows in few)


def test_a_linked_case_shows_the_words_only_while_it_may_use_the_copy(cited, client):
    assert client.post("/api/proceedings/C1/linked-cases", {"code": "C3"}, format="json").status_code == 201
    sent = client.post("/api/proceedings/C1/evidence-to-linked-case", {"case": "C3", "labels": [cited["file"]]}, format="json")
    there = sent.json()["sent"][0]["to_label"]
    made = client.post("/api/proceedings/C3/transcripts", {"label": there}, format="json")
    assert made.status_code == 201, made.content
    anchor = client.post(f"/api/proceedings/C3/transcripts/{made.json()['id']}/anchor", {"range": "45:4–45:5"}, format="json").json()
    ClaimIssue.objects.create(proceeding=Proceeding.objects.get(code="C3"), local_id="TZ3", title="Delay (test)")
    assert client.post("/api/proceedings/C3/evidence-uses", {"claim": "TZ3", "anchor_id": anchor["anchor_id"], "direction": "supports"},
                       format="json").status_code == 201
    panel = f"/api/proceedings/C1/evidence/{cited['file']}/linked-cases"
    use = next(r for r in client.get(panel).json() if r["case"]["code"] == "C3")["uses"][0]
    assert use["words"] == places.shown(fresh(cited))[:300] and use["quote"] == fresh(cited).quote[:300]
    UseGrant.objects.filter(proceeding__code="C3", acquisition__evidence_item__label=there).update(status="revoked")
    resp = client.get(panel)
    row = next(r for r in resp.json() if r["case"]["code"] == "C3")
    assert row["used"] is False and "uses" not in row
    assert "A.  I said" not in resp.content.decode() and use["words"].split("\n")[0] not in resp.content.decode()
