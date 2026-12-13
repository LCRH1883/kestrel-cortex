"""Reading the names and dates a scan found: groups, statuses, carried decisions, pages and access (M3, increment 3).

Invented names and documents only. Decisions are written here the canonical way (an anchor on the exact text and the
full provenance), so these tests do not depend on the review API.
"""

import hashlib
import json

from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.ai.services import mention_candidates
from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.jobs import queue_extraction, run_extraction
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401
from caseorg_core.sync.identity import uuid_for, uuid_for_pk

from .mention_models import MentionDecision, MentionRow
from .services import document_jobs as jobs
from .services import mention_reviews
from .test_mention_jobs import NOTES, finish, member, people, scan  # noqa: F401

TEXT = NOTES + "\nCafé visit.\n".encode()  # the last paragraph is not NFC, so it is listed as unread
D = MentionDecision.Outcome


def scanned(user, client, name="review notes.md", text=TEXT):
    version = ingest(user, text, name)
    process(version)
    url, items = scan(client, version)
    finish(items)
    return version, url, items.get()


def rows(item, written=None, kind=None):
    query = MentionRow.objects.filter(item=item).select_related("item__version", "item__run", "item__job", "block")
    if written is not None:
        query = query.filter(written=written)
    if kind is not None:
        query = query.filter(kind=kind)
    return list(query.order_by("pk"))


def decide(row, user, outcome, party=None, reading=""):
    """The canonical write path: anchor on the exact text, decision with full provenance, one activity entry."""
    item, block = row.item, row.block
    where = ({"page": block.page} if block.page is not None else {"block": block.block_key})
    anchor = create_text_anchor(version=item.version, segments=[Segment(start=row.start, end=row.end, **where)],
                                user=user, run=item.run)
    assert anchor.quote == row.written == block.text[row.start:row.end]
    offered, _ = mention_reviews.effective_candidates(row, mention_reviews.people(item.job.proceeding))

    def uuids(ids):
        return [str(u) for u in (uuid_for_pk(Party, p) for p in ids) if u]

    decision = MentionDecision.objects.create(
        proceeding=item.job.proceeding, anchor=anchor, actor=user, fingerprint=row.fingerprint, locator=row.locator,
        kind=row.kind, outcome=outcome, party=party, reading=reading,
        provenance={"reading": str(uuid_for(item.run)), "source_hash": item.source_hash, "source_key": row.source_key,
                    "rule": item.rule, "engine": mention_candidates.ENGINE, "written": row.written, "term": row.term,
                    "start": row.start, "end": row.end, "candidates": uuids(row.candidates),
                    "offered": uuids(offered), "readings": list(row.readings), "precision": row.precision,
                    "segment": row.segment, "reviewer": user.get_username()[:150], "rejections": []})
    assert jobs.log(item.job, outcome, "mentions", decision=decision.pk, version=item.version_id,
                    reading=item.run_id, generation=item.run.generation, rule=item.rule, rejections=0)
    return decision


def get(client, url, **params):
    response = client.get(url, params)
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    return response.json()


def listed(client, url, **params):
    return get(client, f"{url}/mentions", **params)["rows"]


def by_key(client, url):
    return {g["key"]: g for g in get(client, f"{url}/mentions/groups")["groups"]}


def test_groups_split_shared_names_from_people_dates_and_unread_text(user, client, people):
    alex, jordan, seoyeon = people
    _, url, item = scanned(user, client)
    [kim] = rows(item, "Kim")
    shared = mention_reviews.group_key(kim, (alex.id, jordan.id))
    groups = get(client, f"{url}/mentions/groups")["groups"]
    keys = [g["key"] for g in groups]
    assert keys == [f"p{alex.id}", f"p{jordan.id}", f"p{seoyeon.id}", shared, "d", "da", "u"]
    assert shared.startswith("s") and "Kim" not in shared and "kim" not in shared
    # The key follows who is offered, not the written name, so a URL never reveals the name.
    assert shared == mention_reviews.group_key(kim, (jordan.id, alex.id))
    assert shared[1:] != hashlib.sha256(b"Kim").hexdigest()[:8]
    roles = case_people.members(Proceeding.objects.get(code="C1"))
    first = groups[0]
    assert first["kind"] == "person" and first["people"] == [
        {"id": alex.id, "name": "Alex Kim", "role_label": roles[alex.id]}] and roles[alex.id]
    found = {g["key"]: (g["kind"], g["total"], g["pending"]) for g in groups}
    assert found == {f"p{alex.id}": ("person", 1, 1), f"p{jordan.id}": ("person", 2, 2),
                     f"p{seoyeon.id}": ("person", 1, 1), shared: ("shared", 1, 1), "d": ("date", 2, 2),
                     "da": ("ambiguous_date", 1, 1), "u": ("unread", 1, 0)}
    assert [p["id"] for p in groups[3]["people"]] == [alex.id, jordan.id]
    here = Proceeding.objects.get(code="C1")
    for person in (alex, jordan):
        name_rejections.reject(proceeding=here, party_id=person.id, value="Kim", user=user)
    groups = get(client, f"{url}/mentions/groups")["groups"]
    assert [g["key"] for g in groups][3:] == ["x", "d", "da", "u"]
    assert (groups[3]["kind"], groups[3]["total"], groups[3]["pending"], groups[3]["people"]) == ("excluded", 1, 1, [])
    [row] = listed(client, url, group="x")
    assert row["status"] == "excluded" and row["candidates"] == []
    assert {p["id"] for p in row["excluded"]} == {alex.id, jordan.id}


def test_statuses_decisions_seen_before_and_next(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client)
    [kim] = rows(item, "Kim")
    [both] = rows(item, "03/04/2025")
    linked = decide(kim, user, D.LINKED, party=alex)
    kept = decide(both, user, D.KEEP_READINGS)
    pending = listed(client, url)
    assert kim.pk not in {r["id"] for r in pending} and both.pk not in {r["id"] for r in pending}
    assert {r["status"] for r in pending} == {"pending"} and len(pending) == 6
    [decided] = listed(client, url, status="decided")
    assert decided["id"] == kim.pk and decided["open"] is None and decided["role"] == "mentioned"
    assert decided["decision"]["id"] == linked.pk and decided["decision"]["outcome"] == "linked"
    assert decided["decision"]["person"] == {"id": alex.id, "name": "Alex Kim"}
    assert decided["decision"]["anchor"] == linked.anchor_id and decided["decision"]["reviewer"] == "tester"
    [opened] = listed(client, url, status="open")
    assert opened["id"] == both.pk and opened["decision"] is None and opened["open"]["id"] == kept.pk
    assert opened["readings"] == ["2025-03-04", "2025-04-03"] and opened["precision"] == "day"
    assert opened["group"] == "da"
    [unread] = listed(client, url, status="unread")
    assert unread["kind"] == "unread" and unread["reason"] == "not_nfc" and unread["written"] == ""
    assert len(listed(client, url, status="all")) == 9
    seen = {r["written"]: r["seen_before"] for r in listed(client, url, kind="name")}
    assert seen["Alex Kim"] is True and seen["박서연"] is False  # the same paragraph as the decided "Kim"
    shown = {r["id"]: r for r in listed(client, url, status="all")}
    source = shown[kim.pk]["source"]
    assert source == {"item": item.pk, "label": item.version.evidence_item.label, "version": 1, "page": None,
                      "block_key": kim.block.block_key, "locator": kim.locator}
    assert shown[kim.pk]["candidates"] == [{"id": alex.id, "name": "Alex Kim"}, {"id": jordan.id, "name": "Jordan Kim"}]
    first = get(client, f"{url}/mentions/next")
    assert first["mention"]["id"] == pending[0]["id"] and first["group"] == pending[0]["group"]
    jordans = [r.pk for r in rows(item, "Jordan Kim")]
    step = get(client, f"{url}/mentions/next", after=jordans[0], group=f"p{jordan.id}")
    assert step == {"group": f"p{jordan.id}", "mention": shown[jordans[1]] | {"status": "pending"}}
    assert get(client, f"{url}/mentions/next", after=jordans[1], group=f"p{jordan.id}") is None


def test_next_pending_stays_in_the_selected_document(user, client, people):
    alex, _, _ = people
    first = ingest(user, b"Alex Kim met here.\n", "first.md")
    second = ingest(user, b"Alex Kim arrived on 2025-03-04.\n", "second.md")
    for version in (first, second):
        process(version)
    url, items = scan(client, first, second)
    finish(items)
    outside, inside = items.order_by("pk")
    endpoint = f"{url}/mentions/next"
    group = f"p{alex.pk}"
    [name, day] = listed(client, url, source=inside.pk)
    assert get(client, endpoint, group=group)["mention"]["source"]["item"] == outside.pk
    assert get(client, endpoint, group=group, source=inside.pk)["mention"] == name
    assert get(client, endpoint, after=name["id"], source=inside.pk)["mention"] == day
    assert get(client, endpoint, after=name["id"], source=inside.pk, group=group) is None
    assert get(client, endpoint, after=day["id"], source=inside.pk) is None
    assert get(client, endpoint, source=inside.pk + 1000) is None
    assert client.get(endpoint, {"source": "0"}).status_code == 400


def test_a_decision_carries_to_a_new_reading_and_returns_when_the_name_is_ruled_out(user, client, people):
    alex, jordan, _ = people
    version, url, item = scanned(user, client)
    [kim] = rows(item, "Kim")
    linked = decide(kim, user, D.LINKED, party=alex)
    run = queue_extraction(version)
    run_extraction(run.pk)
    later, items = scan(client, version)
    finish(items)
    [again] = rows(items.get(), "Kim")
    assert again.item.run_id == run.pk != kim.item.run_id and again.source_key == kim.source_key
    [carried] = listed(client, later, status="decided")
    assert carried["id"] == again.pk and carried["decision"]["id"] == linked.pk
    assert by_key(client, later)[carried["group"]]["pending"] == 0
    name_rejections.reject(proceeding=Proceeding.objects.get(code="C1"), party_id=alex.id, value="Kim", user=user)
    [changed] = listed(client, later, status="changed")
    assert changed["id"] == again.pk and changed["group"] == f"p{jordan.id}"
    assert changed["decision"]["person"]["id"] == alex.id and [p["id"] for p in changed["excluded"]] == [alex.id]
    assert again.pk in {r["id"] for r in listed(client, later)}  # back with the reviewer
    assert by_key(client, later)[f"p{jordan.id}"]["pending"] == 3
    [exact] = listed(client, url, status="decided")  # the reading where it was decided keeps the decision
    assert exact["id"] == kim.pk and exact["status"] == "decided"


def test_the_latest_review_carries_to_a_third_reading(user, client, people):
    alex, jordan, _ = people
    version, _, item = scanned(user, client)
    decide(rows(item, "Kim")[0], user, D.LINKED, party=alex)
    here = Proceeding.objects.get(code="C1")

    def reread():
        run = queue_extraction(version)
        run_extraction(run.pk)
        url, items = scan(client, version)
        finish(items)
        return url, items.get()

    second, middle = reread()
    [kim] = rows(middle, "Kim")
    name_rejections.reject(proceeding=here, party_id=alex.id, value="Kim", user=user)
    [changed] = listed(client, second, status="changed")
    assert changed["id"] == kim.pk
    relinked = decide(kim, user, D.LINKED, party=jordan)  # decided again on the middle reading
    third, _ = reread()
    for withdrawn in (False, True):
        [carried] = listed(client, third, status="decided", kind="name")
        assert carried["decision"]["id"] == relinked.pk and carried["decision"]["person"]["id"] == jordan.id, withdrawn
        name_rejections.withdraw_pair(proceeding=here, party_id=alex.id, value="Kim", user=user)


def test_snippets_are_cut_on_the_server_in_code_points(user, client, people):
    text = ("가" * 100 + " Alex Kim " + "나" * 100 + "\n\nJordan Kim, briefly.\n").encode()
    _, url, item = scanned(user, client, "long notes.md", text)
    shown = {r["written"]: r["snippet"] for r in listed(client, url)}
    long = shown["Alex Kim"]
    assert long["text"] == "Alex Kim"
    assert long["before"] == "…" + "가" * 69 + " " and long["after"] == " " + "나" * 69 + "…"
    assert shown["Jordan Kim"] == {"before": "", "text": "Jordan Kim", "after": ", briefly."}


def test_pages_filters_and_bad_requests(user, client, people):
    alex, _, _ = people
    _, url, item = scanned(user, client, "many notes.md", ("Alex Kim, " * 60 + "on 2025-03-04.\n").encode())
    names = [r.pk for r in rows(item, kind="name")]
    page = get(client, f"{url}/mentions", status="all")
    assert [r["id"] for r in page["rows"]] == sorted(names + [rows(item, kind="date")[0].pk])[:50]
    assert page["next"] == page["rows"][-1]["id"]
    rest = get(client, f"{url}/mentions", status="all", cursor=page["next"])
    assert len(rest["rows"]) == 11 and rest["next"] is None
    assert len(listed(client, url, group=f"p{alex.id}", cursor=names[9])) == 50
    assert [r["kind"] for r in listed(client, url, kind="date")] == ["date"]
    assert listed(client, url, kind="date", group=f"p{alex.id}") == []
    assert len(listed(client, url, source=item.pk, kind="name", status="all")) == 50
    assert listed(client, url, source=item.pk + 1000) == []
    status = client.get(f"{url}/mentions").json()
    assert set(status) == {"rows", "next"}, "the job status catch-all must not answer this route"
    for params in ({"status": "done"}, {"kind": "person"}, {"cursor": "-1"}, {"cursor": "x"}, {"source": "0"},
                   {"group": "Kim"}, {"group": "sKim"}, {"group": "p0"}):
        assert client.get(f"{url}/mentions", params).status_code == 400, params
    assert client.get(f"{url}/mentions/next", {"after": "x"}).status_code == 400
    assert client.get(f"{url}/mentions/next", {"group": "Alex"}).status_code == 400


def test_other_cases_revoked_sources_and_statement_jobs_get_404(user, client, people):
    from .test_document_jobs import CSV, start

    version, url, _ = scanned(user, client)
    for tail in ("/mentions", "/mentions/groups", "/mentions/next"):
        assert client.get(url.replace("/C1/", "/C2/") + tail).status_code == 404
    sheet = ingest(user, CSV, "review sheet.csv")
    process(sheet)
    statements, items = start(client, sheet)
    jobs.execute(items.get().pk)
    for tail in ("/mentions", "/mentions/groups", "/mentions/next"):
        assert client.get(statements + tail).status_code == 404
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=version.blob).update(status="revoked")
    for tail in ("/mentions", "/mentions/groups", "/mentions/next"):
        assert client.get(url + tail).status_code == 404


def test_reading_cost_does_not_grow_with_rows(user, client, people):
    alex, _, _ = people
    versions = [ingest(user, NOTES + f"\nNote {n}.\n".encode(), f"cost {n}.md") for n in range(3)]
    for v in versions:
        process(v)
    counts = []
    for chosen in (versions[:1], versions):
        url, items = scan(client, *chosen)
        finish(items)
        for item in items.all():
            kim = rows(item, "Kim")[0]
            if not MentionDecision.objects.filter(fingerprint=kim.fingerprint).exists():  # one reading, one decision
                decide(kim, user, D.LINKED, party=alex)
        with CaptureQueriesContext(connection) as grouped:
            get(client, f"{url}/mentions/groups")
        with CaptureQueriesContext(connection) as listing:
            assert len(listed(client, url, status="all")) == 8 * len(chosen)
        counts.append((len(grouped), len(listing)))
    assert counts[0] == counts[1], counts


def test_no_frozen_names_or_digests_in_responses(user, client, people):
    _, url, item = scanned(user, client)
    decide(rows(item, "Kim")[0], user, D.NONE_OF_THEM)
    bodies = [client.get(f"{url}/mentions/groups").content, client.get(f"{url}/mentions", {"status": "all"}).content,
              client.get(f"{url}/mentions/next").content]
    for body in bodies:
        text = body.decode()
        assert item.options["names"] not in text and '"terms"' not in text and '"mapping"' not in text
        assert item.source_hash not in text and '"fingerprint"' not in text and '"source_key"' not in text


def test_name_rejections_list_people_still_in_the_case(user, client, people):
    from caseorg_core.cases import merge as merging

    alex, jordan, _ = people
    here = Proceeding.objects.get(code="C1")
    first = name_rejections.reject(proceeding=here, party_id=alex.id, value="Kim", user=user)
    gone = member("Sam Kim", "Kim")
    left = name_rejections.reject(proceeding=here, party_id=gone.id, value="Kim", user=user)
    ProceedingParty.objects.filter(party=gone).delete()
    withdrawn = name_rejections.reject(proceeding=here, party_id=jordan.id, value="Jordan Kim", user=user)
    name_rejections.withdraw(rejection=withdrawn, user=user)
    merged = name_rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=user)
    merging.merge(merged=jordan, kept=alex, user=user)
    response = client.get("/api/proceedings/C1/intelligence/name-rejections")
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    body = response.json()
    assert [r["id"] for r in body] == [first.pk, merged.pk] and left.pk not in {r["id"] for r in body}
    assert body[0]["person"] == {"id": alex.id, "name": "Alex Kim"} and body[0]["name"] == first.term
    assert body[1]["person"]["id"] == alex.id and body[0]["origin"] == "document"
    assert body[0]["reviewer"] == "tester" and body[0]["created"]
    assert json.loads(client.get("/api/proceedings/C2/intelligence/name-rejections").content) == []
    assert client.get("/api/proceedings/NOPE/intelligence/name-rejections").status_code == 404
