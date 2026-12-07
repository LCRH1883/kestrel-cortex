"""Tests for proceeding-scoped tasks, source inference, isolation, and search."""

from datetime import timedelta

import pytest
from django.utils import timezone

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.citations.testing import make_source

from .models import Task


@pytest.fixture(autouse=True)
def _no_seeded_tasks(request):
    """The demo seed adds analysis gap tasks to C1; these tests start from an empty task list."""
    if "world" in request.fixturenames:
        request.getfixturevalue("world")
        Task.objects.all().delete()


def test_crud_and_completed_at_transitions(world):
    client = world["client"]
    # Create
    resp = client.post("/api/proceedings/C1/tasks", {
        "title": "Follow up on disclosure",
        "description": "Check missing bank statements",
        "priority": "high",
        "assignee": "Counsel",
    }, format="json")
    assert resp.status_code == 201, resp.content
    created = resp.json()
    tid = created["id"]
    assert created["status"] == "todo"
    assert created["priority"] == "high"
    assert created["assignee"] == "Counsel"
    assert created["completed_at"] is None

    # Read detail
    detail = client.get(f"/api/proceedings/C1/tasks/{tid}")
    assert detail.status_code == 200
    assert detail.json()["title"] == "Follow up on disclosure"

    # Transition to done sets completed_at
    done = client.patch(f"/api/proceedings/C1/tasks/{tid}", {"status": "done"}, format="json")
    assert done.status_code == 200
    assert done.json()["status"] == "done"
    assert done.json()["completed_at"] is not None

    # Reopening clears completed_at
    reopened = client.patch(f"/api/proceedings/C1/tasks/{tid}", {"status": "in_progress"}, format="json")
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "in_progress"
    assert reopened.json()["completed_at"] is None

    # Delete
    deleted = client.delete(f"/api/proceedings/C1/tasks/{tid}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": tid}
    assert client.get(f"/api/proceedings/C1/tasks/{tid}").status_code == 404


def test_filtering_counts_and_ordering(world):
    client = world["client"]
    today = timezone.localdate()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    next_week = (today + timedelta(days=7)).isoformat()

    # Create tasks with varied statuses, priorities, due dates, and source IDs
    t_done = client.post("/api/proceedings/C1/tasks", {
        "title": "Completed urgent task",
        "status": "done",
        "priority": "urgent",
        "due_date": yesterday,
    }, format="json").json()
    t_normal_overdue = client.post("/api/proceedings/C1/tasks", {
        "title": "Overdue normal task",
        "priority": "normal",
        "due_date": yesterday,
        "claim_local_id": "A12",
    }, format="json").json()
    t_urgent_later = client.post("/api/proceedings/C1/tasks", {
        "title": "Urgent future task",
        "priority": "urgent",
        "due_date": next_week,
        "evidence_label": "EV-0042",
    }, format="json").json()
    t_high_soon = client.post("/api/proceedings/C1/tasks", {
        "title": "High soon task",
        "status": "waiting",
        "priority": "high",
        "due_date": tomorrow,
        "draft_id": 25,
    }, format="json").json()

    # Ordering: active before done; urgent -> high -> normal; done last
    all_resp = client.get("/api/proceedings/C1/tasks?status=all").json()
    assert all_resp["counts"] == {"open": 3, "done": 1, "overdue": 1, "total": 4}
    assert [r["id"] for r in all_resp["results"]] == [
        t_urgent_later["id"],
        t_high_soon["id"],
        t_normal_overdue["id"],
        t_done["id"],
    ]

    # status=open excludes done
    open_resp = client.get("/api/proceedings/C1/tasks?status=open").json()
    assert len(open_resp["results"]) == 3
    assert t_done["id"] not in [r["id"] for r in open_resp["results"]]
    assert open_resp["counts"]["total"] == 4

    # overdue=1 returns only open tasks past due_date (not done tasks past due_date)
    overdue_resp = client.get("/api/proceedings/C1/tasks?overdue=1").json()
    assert [r["id"] for r in overdue_resp["results"]] == [t_normal_overdue["id"]]
    assert overdue_resp["results"][0]["is_overdue"] is True

    # Filter by claim_local_id, evidence_label, draft_id, priority, q
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?claim_local_id=A12").json()["results"]] == [
        t_normal_overdue["id"]
    ]
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?evidence_label=EV-0042").json()["results"]] == [
        t_urgent_later["id"]
    ]
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?draft_id=25").json()["results"]] == [
        t_high_soon["id"]
    ]
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?priority=high").json()["results"]] == [
        t_high_soon["id"]
    ]
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?q=EV-0042").json()["results"]] == [
        t_urgent_later["id"]
    ]


def test_source_url_inference(world):
    client = world["client"]
    make_source(world["user"], world["C1"], "EV-8801", [("Page one text.", "embedded"), ("Page two text.", "embedded")])
    anchor = client.post(
        "/api/proceedings/C1/anchors",
        {"label": "EV-8801", "version": 1, "page": 2, "start": 0, "end": 8},
        format="json",
    ).json()

    # Claim inference
    t_claim = client.post("/api/proceedings/C1/tasks", {
        "title": "Verify claim A7",
        "claim_local_id": "A7",
    }, format="json").json()
    assert t_claim["source_kind"] == "claim"
    assert t_claim["source_label"] == "A7"
    assert t_claim["source_url"] == "/c/C1/claims/A7"

    # Evidence + anchor inference
    t_ev_anchor = client.post("/api/proceedings/C1/tasks", {
        "title": "Check quote on page 2",
        "evidence_label": "EV-8801",
        "anchor_id": anchor["id"],
    }, format="json").json()
    assert t_ev_anchor["source_kind"] == "evidence"
    assert t_ev_anchor["source_label"] == "EV-8801 p.2"
    assert t_ev_anchor["source_url"] == f"/c/C1/read/EV-8801?v=1&page=2&anchor={anchor['id']}"

    # Evidence without anchor
    t_ev = client.post("/api/proceedings/C1/tasks", {
        "title": "Review full PDF",
        "evidence_label": "EV-8801",
    }, format="json").json()
    assert t_ev["source_url"] == "/c/C1/read/EV-8801"
    assert t_ev["source_label"] == "EV-8801"

    # Draft inference
    t_draft = client.post("/api/proceedings/C1/tasks", {
        "title": "Polish draft note",
        "draft_id": 42,
    }, format="json").json()
    assert t_draft["source_kind"] == "draft"
    assert t_draft["source_label"] == "Note #42"
    assert t_draft["source_url"] == "/c/C1/drafts/42"

    # Correspondence inference
    t_corr = client.post("/api/proceedings/C1/tasks", {
        "title": "Reply to opposing counsel email",
        "correspondence_label": "EV-0099",
    }, format="json").json()
    assert t_corr["source_kind"] == "correspondence"
    assert t_corr["source_label"] == "EV-0099"
    assert t_corr["source_url"] == "/c/C1/correspondence/EV-0099"

    # Explicit source_url is preserved
    t_explicit = client.post("/api/proceedings/C1/tasks", {
        "title": "Custom link",
        "claim_local_id": "A7",
        "source_url": "/c/C1/custom",
        "source_label": "Custom A7",
    }, format="json").json()
    assert t_explicit["source_url"] == "/c/C1/custom"
    assert t_explicit["source_label"] == "Custom A7"


def test_cross_proceeding_isolation(world):
    client = world["client"]
    t1 = client.post("/api/proceedings/C1/tasks", {"title": "C1 secret task"}, format="json").json()
    t2 = client.post("/api/proceedings/C2/tasks", {"title": "C2 own task"}, format="json").json()

    c1_ids = [r["id"] for r in client.get("/api/proceedings/C1/tasks").json()["results"]]
    c2_ids = [r["id"] for r in client.get("/api/proceedings/C2/tasks").json()["results"]]
    assert c1_ids == [t1["id"]]
    assert c2_ids == [t2["id"]]

    # C2 cannot read, edit, or delete C1's task
    assert client.get(f"/api/proceedings/C2/tasks/{t1['id']}").status_code == 404
    assert client.patch(f"/api/proceedings/C2/tasks/{t1['id']}", {"title": "Hacked"}, format="json").status_code == 404
    assert client.delete(f"/api/proceedings/C2/tasks/{t1['id']}").status_code == 404
    assert Task.objects.filter(pk=t1["id"], title="C1 secret task").exists()


def test_global_search_finds_tasks_scoped_to_proceeding(world):
    client = world["client"]
    t1 = client.post("/api/proceedings/C1/tasks", {
        "title": "Subpoena xylophone appraiser",
        "description": "Prepare affidavit before mediation",
        "claim_local_id": "A12",
    }, format="json").json()

    c1_search = client.get("/api/proceedings/C1/search?q=xylophone").json()
    task_hits = [h for h in c1_search["results"] if h["kind"] == "task"]
    assert len(task_hits) == 1
    assert task_hits[0]["id"] == t1["id"]
    assert task_hits[0]["url"] == f"/c/C1/tasks?id={t1['id']}"
    assert task_hits[0]["title"] == "Subpoena xylophone appraiser"

    # C2 search must not return C1's task
    c2_search = client.get("/api/proceedings/C2/search?q=xylophone").json()
    assert [h for h in c2_search["results"] if h["kind"] == "task"] == []


# ------------------------------------------------------------------ analysis gap fields


def _gap_task(world, **fields):
    return Task.objects.create(proceeding=world["C1"], created_by=world["user"], source_kind="analysis", **fields)


def test_gap_fields_serialized_and_filtered(world):
    client = world["client"]
    ordinary = client.post("/api/proceedings/C1/tasks", {"title": "Ordinary task"}, format="json").json()
    assert ordinary["gap_type"] == "" and ordinary["gap_type_label"] == "" and ordinary["gap_key"] == ""
    assert ordinary["target_kind"] == "" and ordinary["target_id"] is None and ordinary["rationale"] == ""
    gap = _gap_task(world, title="Find a supporting source for P8", gap_type="unsupported_premise",
                    gap_key="prop:1:unsupported_premise", target_kind="prop", target_id=1)
    other = _gap_task(world, title="Check pinpoint", gap_type="unverified_authority",
                      gap_key="pin:3:unverified_authority", target_kind="pin", target_id=3)

    out = client.get(f"/api/proceedings/C1/tasks/{gap.id}").json()
    assert out["gap_type"] == "unsupported_premise"
    assert out["gap_type_label"] == "Required premise has no supporting source"
    assert out["gap_key"] == "prop:1:unsupported_premise" and out["target_kind"] == "prop" and out["target_id"] == 1

    ids = lambda q: [r["id"] for r in client.get(f"/api/proceedings/C1/tasks?{q}").json()["results"]]  # noqa: E731
    assert set(ids("analysis=1")) == {gap.id, other.id}
    assert ids("gap_type=unverified_authority") == [other.id]
    assert set(ids("status=all")) == {ordinary["id"], gap.id, other.id}
    assert client.get("/api/proceedings/C1/tasks?gap_type=bogus").status_code == 400


def test_not_pursued_status_and_rationale(world):
    client = world["client"]
    gap = _gap_task(world, title="Add an authority", gap_type="missing_authority",
                    gap_key="element:9:missing_authority", target_kind="element", target_id=9)
    url = f"/api/proceedings/C1/tasks/{gap.id}"
    # Not pursued and deferred (waiting) need a reason on a gap task
    assert client.patch(url, {"status": "not_pursued"}, format="json").status_code == 400
    assert client.patch(url, {"status": "waiting", "rationale": "  "}, format="json").status_code == 400
    resp = client.patch(url, {"status": "not_pursued", "rationale": "Settled; no pinpoint needed"}, format="json")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["status"] == "not_pursued" and body["status_label"] == "Not pursued"
    assert body["rationale"] == "Settled; no pinpoint needed" and body["completed_at"] is None
    # closed: not in open lists or open counts
    listing = client.get("/api/proceedings/C1/tasks?status=open").json()
    assert gap.id not in [r["id"] for r in listing["results"]]
    assert listing["counts"]["open"] == 0
    assert [r["id"] for r in client.get("/api/proceedings/C1/tasks?status=not_pursued").json()["results"]] == [gap.id]
    # clearing the rationale while not pursued is refused; reopening keeps working
    assert client.patch(url, {"rationale": ""}, format="json").status_code == 400
    assert client.patch(url, {"status": "todo"}, format="json").json()["status"] == "todo"


def test_ordinary_tasks_unchanged_by_gap_rules(world):
    client = world["client"]
    t = client.post("/api/proceedings/C1/tasks", {"title": "Wait for reply", "status": "waiting"}, format="json")
    assert t.status_code == 201 and t.json()["status"] == "waiting"
    tid = t.json()["id"]
    assert client.patch(f"/api/proceedings/C1/tasks/{tid}", {"status": "waiting"}, format="json").status_code == 200
    # an ordinary task may be marked not pursued too, with a reason
    assert client.post("/api/proceedings/C1/tasks", {"title": "Drop", "status": "not_pursued"},
                       format="json").status_code == 400
    ok = client.patch(f"/api/proceedings/C1/tasks/{tid}", {"status": "not_pursued", "rationale": "Overtaken"},
                      format="json")
    assert ok.status_code == 200 and ok.json()["gap_type"] == ""
