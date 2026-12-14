"""Pattern hypotheses.

Small synthetic world built here (no seed data), shared with ``test_storyline``:

- PT1, PT2: two proceedings. ``EV-PS`` and ``EV-PS2`` are permitted in both; ``EV-PX`` only in PT2 (so it is
  restricted in PT1, like the relationship-map restricted bridge).
- Parties: Pat Lee (PT1 plaintiff), Harbour Co (no proceeding role), Gale (role only on a PT2-only event);
  Other Party is PT2's defendant.
- PT1 events: E5 "between May 1 and May 5, 2024" (Lee author), E1 May 8, 2024 (PT1+PT2; Lee recipient, Harbour
  actor; Lee's account on EV-PS), E2 May 20, 2024 (Lee witness; account on EV-PS2), E3 June 2024, month (Lee
  actor; an account on EV-PX, hidden in PT1), E4 undated (Lee witness), E6 July 1, 2024 (no participant).
  EH April 1, 2024 is linked to PT2 only (Lee and Gale roles): a hidden pattern member in PT1.
- Relations: E5 contributed to E1 (disputed); E1 precedes E2 resting on EV-PX (hidden everywhere E2 is
  visible); E2 precedes E3 rejected; E1 precedes EH (visible in PT2 only).
- INC-1 (PT1): E1 core, E5 contributing. INC-2 (PT1): E6 core. INC-9 belongs to PT2.
- PAT-1 (PT1): E1 candidate (cites EV-PS), E4 candidate, E2 reviewed (cites EV-PX: hidden in PT1),
  E3 counterexample, INC-2 context, EH candidate (hidden in PT1).
"""

from datetime import date

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource

from .models import Incident, IncidentEvent, PatternHypothesis, PatternMember
from .test_graph import PASSWORD, _source

GENERIC = {"detail": "No such record in this proceeding."}
BANNED = ("coordinated", "proved", "proven", "caused", "proof")


def _ev(user, desc, procs, **dates):
    dates.setdefault("precision", "day")
    e = Event.objects.create(description=desc, created_by=user, **dates)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("patterner", password=PASSWORD)
    pt1, pt2 = (
        Proceeding.objects.create(code=f"PT{i}", court_file_number=f"S-PT{i}", court="Test", title=f"Pattern {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    _, _, shared = _source(user, "EV-PS", [pt1, pt2])
    _, _, shared2 = _source(user, "EV-PS2", [pt1, pt2])
    _, _, private = _source(user, "EV-PX", [pt2])
    lee = Party.objects.create(name="Pat Lee", kind="person")
    harbour = Party.objects.create(name="Harbour Co", kind="organization")
    gale = Party.objects.create(name="Gale", kind="person")
    other = Party.objects.create(name="Other Party", kind="person")
    lee_pp = ProceedingParty.objects.create(proceeding=pt1, party=lee, role="plaintiff", side="ours")
    other_pp = ProceedingParty.objects.create(proceeding=pt2, party=other, role="defendant", side="opposing")

    e5 = _ev(user, "Approval request still pending", [pt1], date_start=date(2024, 5, 1), date_end=date(2024, 5, 5),
             range_meaning="between")
    e1 = _ev(user, "Oral instruction to stop the work", [pt1, pt2], date_start=date(2024, 5, 8))
    e2 = _ev(user, "Signed memo to stop the work", [pt1], date_start=date(2024, 5, 20))
    e3 = _ev(user, "Contractor asked to pause", [pt1], precision="month", date_start=date(2024, 6, 1))
    e4 = _ev(user, "Crew remark about restarting", [pt1], precision="unknown")
    e6 = _ev(user, "Second notice to hold the work", [pt1], date_start=date(2024, 7, 1))
    eh = _ev(user, "PT2-only instruction", [pt2], date_start=date(2024, 4, 1))

    for e, party, role in ((e5, lee, "author"), (e1, lee, "recipient"), (e1, harbour, "actor"),
                           (e2, lee, "witness"), (e3, lee, "actor"), (e4, lee, "witness"),
                           (eh, lee, "actor"), (eh, gale, "witness")):
        EventRole.objects.create(event=e, party=party, role=role)
    EventAccount.objects.create(event=e1, anchor=shared, party=lee, recorded_on=date(2024, 5, 8),
                                date_start=date(2024, 5, 8), precision="day", created_by=user)
    EventAccount.objects.create(event=e2, anchor=shared2, recorded_on=date(2024, 5, 20),
                                date_start=date(2024, 5, 20), precision="day", created_by=user)
    EventAccount.objects.create(event=e3, anchor=private, recorded_on=date(2024, 6, 3),
                                date_start=date(2024, 6, 1), precision="month", created_by=user)

    contributed = EventRelation.objects.create(from_event=e5, to_event=e1, kind="contributed_to",
                                               dispute_state="disputed", created_by=user)
    hidden_rel = EventRelation.objects.create(from_event=e1, to_event=e2, kind="precedes", created_by=user)
    RelationSource.objects.create(relation=hidden_rel, anchor=private, created_by=user)
    rejected = EventRelation.objects.create(from_event=e2, to_event=e3, kind="precedes", review_status="rejected",
                                            created_by=user)
    to_hidden = EventRelation.objects.create(from_event=e1, to_event=eh, kind="precedes", created_by=user)

    inc1 = Incident.objects.create(proceeding=pt1, local_id="INC-1", label="Stoppage", created_by=user)
    IncidentEvent.objects.create(incident=inc1, event=e1, role="core")
    IncidentEvent.objects.create(incident=inc1, event=e5, role="contributing")
    inc2 = Incident.objects.create(proceeding=pt1, local_id="INC-2", label="Second notice", created_by=user)
    IncidentEvent.objects.create(incident=inc2, event=e6, role="core")
    inc9 = Incident.objects.create(proceeding=pt2, local_id="INC-9", label="PT2 incident", created_by=user)
    IncidentEvent.objects.create(incident=inc9, event=e1, role="core")
    claim = ClaimIssue.objects.create(proceeding=pt1, local_id="A1", title="Wrongful stop", advanced_by=lee_pp)

    pattern = PatternHypothesis.objects.create(
        proceeding=pt1, local_id="PAT-1", label="Repeated stop instructions", proposition="Stops without reasons",
        criteria="1. An instruction to stop. 2. No written reason.", proponent=lee_pp, claim=claim, created_by=user,
    )
    R = PatternMember.Relation
    members = {}
    for key, kw in (
        ("e1", {"event": e1, "relation": R.CANDIDATE, "anchor": shared, "explanation": "Oral; no reason given."}),
        ("e4", {"event": e4, "relation": R.CANDIDATE}),
        ("e2", {"event": e2, "relation": R.REVIEWED, "anchor": private, "explanation": "Memo gives no reason."}),
        ("e3", {"event": e3, "relation": R.COUNTEREXAMPLE, "explanation": "Paused at the contractor's request."}),
        ("inc2", {"incident": inc2, "relation": R.CONTEXT}),
        ("eh", {"event": eh, "relation": R.CANDIDATE, "explanation": "Hidden in PT1"}),
    ):
        members[key] = PatternMember.objects.create(pattern=pattern, created_by=user, **kw)
    other_pattern = PatternHypothesis.objects.create(proceeding=pt2, local_id="PAT-1", label="PT2 pattern",
                                                     proposition="Other", created_by=user)

    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username="patterner", password=PASSWORD)
    return {
        "client": client, "user": user, "pt1": pt1, "pt2": pt2, "shared": shared, "shared2": shared2,
        "private": private, "lee": lee, "harbour": harbour, "gale": gale, "lee_pp": lee_pp, "other_pp": other_pp,
        "e1": e1, "e2": e2, "e3": e3, "e4": e4, "e5": e5, "e6": e6, "eh": eh, "inc1": inc1, "inc2": inc2,
        "inc9": inc9, "pattern": pattern, "members": members, "other_pattern": other_pattern,
        "contributed": contributed, "hidden_rel": hidden_rel, "rejected": rejected, "to_hidden": to_hidden,
    }


def api(client, method, path, body=None, status=200, code="PT1"):
    url = f"/api/proceedings/{code}/analysis/{path}"
    resp = getattr(client, method)(url, body, format="json") if body is not None else getattr(client, method)(url)
    assert resp.status_code == status, resp.content
    return resp.json() if resp.content else None


# ------------------------------------------------------------------ reads and visibility


def test_detail_omits_hidden_members_from_rows_counts_span_and_origins(w):
    d = api(w["client"], "get", "patterns/PAT-1")
    assert d["local_id"] == "PAT-1" and d["status"] == "proposed" and d["claim"] == "A1"
    assert d["proponent"] == {"id": w["lee_pp"].id, "name": "Pat Lee"}
    assert d["counts"] == {"candidate": 2, "reviewed": 1, "counterexample": 1, "context": 1}
    # EH (April 1, PT2 only) would start the span; it is hidden, so the span starts on May 8.
    assert d["span"]["date_label"] == "May 8, 2024 – July 1, 2024"
    rows = d["members"]
    assert [m["id"] for m in rows] == [w["members"][k].id for k in ("e1", "e2", "e3", "inc2", "e4")]
    assert w["members"]["eh"].id not in {m["id"] for m in rows}
    assert "PT2-only" not in str(d) and "Hidden in PT1" not in str(d)
    by = {m["id"]: m for m in rows}
    e1 = by[w["members"]["e1"].id]
    assert e1["target"] == {"kind": "event", "id": w["e1"].id, "description": "Oral instruction to stop the work",
                            "date_label": "May 8, 2024", "precision": "day"}
    assert e1["source"]["anchor_id"] == w["shared"].id and e1["source"]["label"] == "EV-PS p. 5"
    assert e1["source"]["href"].startswith("/c/PT1/read/EV-PS?v=1")
    # The reviewed instance cites EV-PX, restricted in PT1: no source row, no label, no count.
    assert by[w["members"]["e2"].id]["source"] is None and "EV-PX" not in str(d)
    inc = by[w["members"]["inc2"].id]["target"]
    assert inc == {"kind": "incident", "id": w["inc2"].id, "local_id": "INC-2", "label": "Second notice",
                   "date_label": "July 1, 2024"}
    # EV-PS (member citation + E1 account) and EV-PS2 (E2 account); EV-PX accounts and citations never count.
    assert d["source_origins"] == 2
    assert d["notice"] == "A hypothesis with review criteria; not a finding of coordinated conduct."


def test_list_counts_visible_members_only(w):
    rows = api(w["client"], "get", "patterns")
    assert [r["local_id"] for r in rows] == ["PAT-1"]
    assert rows[0]["counts"]["candidate"] == 2 and rows[0]["span"]["date_label"].startswith("May 8, 2024")
    other = api(w["client"], "get", "patterns", code="PT2")
    assert [r["label"] for r in other] == ["PT2 pattern"] and other[0]["counts"] == {} and other[0]["span"] is None


def test_another_proceedings_ids_answer_generic_404(w):
    c = w["client"]
    assert api(c, "get", "patterns/PAT-9", status=404) == GENERIC
    assert api(c, "get", "patterns/PAT-1", code="NOPE", status=404) == GENERIC
    # PT2's PAT-1 is its own; PT1's member ids are not addressable from PT2.
    assert api(c, "get", "patterns/PAT-1", code="PT2")["label"] == "PT2 pattern"
    mid = w["members"]["e1"].id
    assert api(c, "patch", f"pattern-members/{mid}", {"explanation": "x"}, status=404, code="PT2") == GENERIC
    # A member whose event is hidden in PT1 is not addressable either.
    assert api(c, "patch", f"pattern-members/{w['members']['eh'].id}", {"relation": "context"},
               status=404) == GENERIC
    assert api(c, "delete", f"pattern-members/{w['members']['eh'].id}", status=404) == GENERIC


# ------------------------------------------------------------------ writes


def test_create_update_revision_and_delete(w):
    c = w["client"]
    assert api(c, "post", "patterns", {"label": "  ", "proposition": "x"}, status=400)["code"] == "invalid"
    assert api(c, "post", "patterns", {"label": "x", "proposition": ""}, status=400)["code"] == "invalid"
    assert api(c, "post", "patterns", {"label": "x", "proposition": "y", "proponent_id": w["other_pp"].id},
               status=404) == GENERIC
    assert api(c, "post", "patterns", {"label": "x", "proposition": "y", "claim": "A99"}, status=404) == GENERIC
    made = api(c, "post", "patterns", {"label": "Late payments", "proposition": "Payments were late",
                                       "criteria": "Paid after the due date", "proponent_id": w["lee_pp"].id,
                                       "claim": "A1"}, status=201)
    assert made["local_id"] == "PAT-2" and made["revision"] == 1 and made["members"] == []
    assert made["counts"] == {} and made["span"] is None and made["source_origins"] == 0

    assert api(c, "patch", "patterns/PAT-2", {"label": "New"}, status=400)["code"] == "revision_required"
    upd = api(c, "patch", "patterns/PAT-2", {"label": "Late payments, reviewed", "status": "reviewed",
                                             "claim": None, "revision": 1})
    assert upd["revision"] == 2 and upd["status_label"] == "Reviewed" and upd["claim"] is None
    assert api(c, "patch", "patterns/PAT-2", {"label": "Stale", "revision": 1}, status=409)["code"] == \
        "stale_revision"
    assert api(c, "patch", "patterns/PAT-2", {"label": "", "revision": 2}, status=400)["code"] == "invalid"
    assert api(c, "get", "patterns/PAT-2")["label"] == "Late payments, reviewed"
    api(c, "delete", "patterns/PAT-2", status=204)
    assert api(c, "get", "patterns/PAT-2", status=404) == GENERIC


def test_members_add_update_delete_and_scope(w):
    c = w["client"]
    made = api(c, "post", "patterns", {"label": "P", "proposition": "Q"}, status=201)
    path = f"patterns/{made['local_id']}/members"
    row = api(c, "post", path, {"event_id": w["e3"].id, "relation": "candidate", "explanation": " fits ",
                                "anchor_id": w["shared2"].id}, status=201)
    assert row["relation"] == "candidate" and row["relation_label"] == "Candidate instance"
    assert row["explanation"] == "fits" and row["source"]["label"] == "EV-PS2 p. 5"
    assert row["target"]["kind"] == "event" and row["target"]["date_label"] == "June 2024"
    assert api(c, "post", path, {"event_id": w["e3"].id}, status=409)["code"] == "duplicate"
    # Hidden or foreign targets and passages: the generic 404.
    assert api(c, "post", path, {"event_id": w["eh"].id}, status=404) == GENERIC
    assert api(c, "post", path, {"incident": "INC-9"}, status=404) == GENERIC
    assert api(c, "post", path, {"incident": str(w["inc9"].id)}, status=404) == GENERIC
    assert api(c, "post", path, {"event_id": w["e1"].id, "anchor_id": w["private"].id}, status=404) == GENERIC
    assert api(c, "post", path, {"event_id": w["e1"].id, "incident": "INC-1"}, status=400)["code"] == "invalid"
    assert api(c, "post", path, {}, status=400)["code"] == "invalid"
    inc = api(c, "post", path, {"incident": "INC-1", "relation": "context"}, status=201)
    assert inc["target"]["local_id"] == "INC-1" and inc["target"]["date_label"] == "May 8, 2024"

    upd = api(c, "patch", f"pattern-members/{row['id']}", {"relation": "counterexample", "anchor_id": None})
    assert upd["relation"] == "counterexample" and upd["source"] is None
    assert api(c, "patch", f"pattern-members/{row['id']}", {"anchor_id": w["private"].id}, status=404) == GENERIC
    detail = api(c, "get", f"patterns/{made['local_id']}")
    assert detail["counts"] == {"counterexample": 1, "context": 1}
    api(c, "delete", f"pattern-members/{row['id']}", status=204)
    assert api(c, "get", f"patterns/{made['local_id']}")["counts"] == {"context": 1}


def test_member_disappears_when_its_event_is_unlinked(w):
    EventLink.objects.filter(event=w["e3"], proceeding=w["pt1"]).delete()
    d = api(w["client"], "get", "patterns/PAT-1")
    assert "counterexample" not in d["counts"]
    assert w["members"]["e3"].id not in {m["id"] for m in d["members"]}


def test_generated_text_is_neutral(w):
    d = api(w["client"], "get", "patterns/PAT-1")
    generated = [d["status_label"], *(m["relation_label"] for m in d["members"])]
    generated += [m["target"]["date_label"] for m in d["members"]] + [d["span"]["date_label"]]
    for text in generated:
        assert not any(word in text.lower() for word in BANNED), text
