"""M3 exit criteria end to end, through the HTTP API only (scan, worker, review, rejections). Invented names only.

(a) Two people who share a surname stay distinct. (b) A name ruled out for someone stays out of a retried scan and a
new scan, and withdrawing it offers it again. (c) An ambiguous numeric date keeps its wording and both readings when
the reviewer decides later, and can be given a reading afterwards. Every response, URL and activity entry is checked
for the scan's frozen names and digests, and activity entries for written names.
"""

import json

import pytest

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Party, PartyMerge
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401

from .document_models import DocumentJobItem
from .mention_models import MentionDecision
from .services import document_jobs as jobs
from .services import mention_scan
from .test_mention_jobs import NOTES, finish, people, scan  # noqa: F401

KIMS = b"Kim one.\n\nKim two.\n\nKim three.\n"
WRITTEN = ("Kim", "Alex", "Jordan", "박서연", "03/04", "March", "2025년")
REJECTIONS = "/api/proceedings/C1/intelligence/name-rejections"


class Api:
    """The test client, remembering every URL asked for and every body returned, to check them all at the end."""

    def __init__(self, client):
        self.client = client
        self.urls, self.bodies = [], []

    def _seen(self, url, response):
        self.urls.append(url)
        self.bodies.append(response.content.decode())
        return response

    def get(self, url, **params):
        response = self._seen(url + json.dumps(params), self.client.get(url, params))
        assert response.status_code == 200, response.content
        return response.json()

    def post(self, url, body=None, status=200):
        response = self._seen(url, self.client.post(url, body or {}, format="json"))
        assert response.status_code == status, response.content
        return response.json()

    def scan(self, version):
        """Start a names-and-dates scan by HTTP and let the worker read it to the end."""
        url, items = scan(self.client, version)
        finish(items)
        assert self.get(url)["state"] == "completed"
        return url, items

    def groups(self, url):
        return {g["key"]: g for g in self.get(f"{url}/mentions/groups")["groups"]}

    def rows(self, url, **params):
        return self.get(f"{url}/mentions", **params)["rows"]

    def review(self, url, row, status=200, **body):
        return self.post(f"{url}/mentions/{row['id']}/review", body, status)


@pytest.fixture
def api(client):
    return Api(client)


def ready(user, data, name):
    version = ingest(user, data, name)
    process(version)
    return version


def ids(people_shown):
    return [p["id"] for p in people_shown]


def shared_key(groups):
    [key] = [k for k, g in groups.items() if g["kind"] == "shared"]
    return key


def last_event():
    return AuditEvent.objects.order_by("-pk").values_list("pk", flat=True).first() or 0


def assert_nothing_leaks(api, since):
    """No frozen names or digest anywhere the client sees; no written name in a URL or an activity entry."""
    items = DocumentJobItem.objects.filter(operation="mentions")
    digests = {i.options["names"] for i in items} | {i.source_hash for i in items}
    digests |= set(items.values_list("mentions__fingerprint", flat=True)) - {None}
    digests |= set(items.values_list("mentions__source_key", flat=True)) - {None}
    assert digests and api.bodies
    for body in api.bodies:
        assert not any(d in body for d in digests)
        assert '"terms"' not in body and '"mapping"' not in body
    for url in api.urls:
        assert not any(w in url for w in WRITTEN) and not any(d in url for d in digests), url
    events = AuditEvent.objects.filter(pk__gt=since)
    assert events.exists()
    for event in events:
        shown = json.dumps(event.detail, ensure_ascii=False) + event.target_label
        assert not any(w in shown for w in WRITTEN), event.action
        assert not any(d in shown for d in digests) and "terms" not in event.detail, event.action


def test_mentions_routes_are_not_the_job_status(user, api, people):
    url, _ = api.scan(ready(user, NOTES, "route check.md"))
    status = api.get(url)
    assert {"state", "sources"} <= set(status)
    for path in ("mentions", "mentions/groups", "mentions/next"):
        body = api.get(f"{url}/{path}")
        assert "state" not in body and "sources" not in body, path
    assert set(api.get(f"{url}/mentions")) == {"rows", "next"}
    assert set(api.get(f"{url}/mentions/groups")) == {"groups"}
    assert set(api.get(f"{url}/mentions/next")) == {"group", "mention"}


def test_two_people_sharing_a_surname_stay_distinct_end_to_end(user, api, people):
    alex, jordan, seoyeon = people
    since = last_event()
    url, _ = api.scan(ready(user, NOTES, "surname review.md"))
    groups = api.groups(url)
    shared = shared_key(groups)
    assert ids(groups[shared]["people"]) == [alex.id, jordan.id]
    assert [p["name"] for p in groups[shared]["people"]] == ["Alex Kim", "Jordan Kim"]
    assert (groups[f"p{alex.id}"]["total"], groups[f"p{jordan.id}"]["total"], groups[f"p{seoyeon.id}"]["total"]) == (
        1, 2, 1)
    [kim] = api.rows(url, group=shared)
    assert kim["written"] == "Kim" and ids(kim["candidates"]) == [alex.id, jordan.id]
    first = api.get(f"{url}/mentions/next")
    assert first["mention"]["id"] == min(r["id"] for r in api.rows(url))

    linked = api.review(url, kim, action="link", party=alex.id)
    assert linked["status"] == "decided" and linked["decision"]["person"] == {"id": alex.id, "name": "Alex Kim"}
    assert linked["rejected"] == []

    jordans = api.rows(url, group=f"p{jordan.id}")
    assert [r["written"] for r in jordans] == ["Jordan Kim", "Jordan Kim"]
    assert all(ids(r["candidates"]) == [jordan.id] and r["status"] == "pending" for r in jordans)
    done = api.post(f"{url}/mentions/bulk", {"ids": [r["id"] for r in jordans], "action": "link", "party": jordan.id})
    assert done["decided"] == 2

    groups = api.groups(url)
    assert groups[shared]["pending"] == 0 and groups[f"p{jordan.id}"]["pending"] == 0
    assert groups[f"p{alex.id}"]["pending"] == 1  # "Alex Kim" itself is still to decide
    decided = {r["id"]: r for r in api.rows(url, status="decided")}
    assert decided[kim["id"]]["decision"]["person"]["id"] == alex.id
    assert all(decided[r["id"]]["decision"]["person"]["id"] == jordan.id for r in jordans)
    following = api.get(f"{url}/mentions/next", after=0)
    assert following["mention"]["id"] not in decided

    # Nothing about either person changed: no merge, same names, and Kim is still both people's name.
    assert not PartyMerge.objects.exists()
    assert list(Party.objects.filter(pk__in=(alex.id, jordan.id)).order_by("pk").values_list("name", "short_name")) == [
        ("Alex Kim", "Kim"), ("Jordan Kim", "Kim")]
    assert api.get(REJECTIONS) == []
    other, _ = api.scan(ready(user, b"Kim phoned on Friday.\n", "later call.md"))
    later = api.groups(other)
    [row] = api.rows(other, group=shared_key(later))
    assert ids(row["candidates"]) == [alex.id, jordan.id] and row["status"] == "pending" and row["decision"] is None
    assert_nothing_leaks(api, since)


def test_a_rejected_alias_stays_out_until_it_is_withdrawn(user, api, people, monkeypatch):
    alex, jordan, _ = people
    monkeypatch.setattr(mention_scan, "SECTIONS", 1)
    since = last_event()
    version = ready(user, KIMS, "alias review.md")
    url, _ = api.scan(version)
    retried_url, retried = scan(api.client, version)
    jobs.execute(retried.get().pk)  # one section read before the name is ruled out
    DocumentJobItem.objects.filter(pk=retried.get().pk).update(state="failed", reason=jobs.REASONS["processing_failed"])
    assert api.get(retried_url)["state"] != "completed"

    groups = api.groups(url)
    shared = shared_key(groups)
    assert groups[shared]["total"] == 3
    kim = api.get(f"{url}/mentions/next", group=shared)["mention"]
    ruled = api.review(url, kim, action="none_of_them", never_match=[jordan.id])
    assert ruled["status"] == "decided" and ruled["rejected"] == [jordan.id]
    [listed] = api.get(REJECTIONS)
    assert listed["person"] == {"id": jordan.id, "name": "Jordan Kim"} and listed["origin"] == "document"
    assert listed["name"].casefold() == "kim"

    # The rest of the first scan now offers only Alex; Jordan is shown as ruled out.
    rest = api.rows(url, status="all")
    assert all(ids(r["candidates"]) == [alex.id] and ids(r["excluded"]) == [jordan.id] for r in rest)

    api.post(retried_url + "/retry")
    finish(retried)
    assert api.get(retried_url)["state"] == "completed"
    again = api.rows(retried_url, status="all")
    assert [r["written"] for r in again] == ["Kim"] * 3
    assert all(ids(r["candidates"]) == [alex.id] for r in again)
    assert ids(again[0]["excluded"]) == [jordan.id]  # read before the rejection, so it was found for both
    assert [ids(r["excluded"]) for r in again[1:]] == [[], []]  # read after: Jordan was never offered
    assert set(api.groups(retried_url)) == {f"p{alex.id}"}

    fresh, _ = api.scan(version)
    assert set(api.groups(fresh)) == {f"p{alex.id}"}
    assert all(ids(r["candidates"]) == [alex.id] and r["excluded"] == [] for r in api.rows(fresh, status="all"))

    withdrawn = api.post(f"{url}/name-rejections/withdraw", {"row": kim["id"], "party": jordan.id})
    assert withdrawn == {"person": jordan.id, "rejected": False, "withdrawn": 1}
    assert api.get(REJECTIONS) == []
    restored, _ = api.scan(version)
    groups = api.groups(restored)
    shared = shared_key(groups)
    assert set(groups) == {shared} and ids(groups[shared]["people"]) == [alex.id, jordan.id]
    assert groups[shared]["total"] == 3 and groups[shared]["pending"] == 2  # the first is decided on this reading
    assert all(ids(r["candidates"]) == [alex.id, jordan.id] for r in api.rows(restored, status="all"))
    assert_nothing_leaks(api, since)


def test_an_ambiguous_date_keeps_its_wording_until_a_reading_is_chosen(user, api, people):
    since = last_event()
    url, _ = api.scan(ready(user, NOTES, "date review.md"))
    groups = api.groups(url)
    assert (groups["da"]["kind"], groups["da"]["total"], groups["da"]["pending"]) == ("ambiguous_date", 1, 1)
    [row] = api.rows(url, group="da")
    assert row["written"] == "03/04/2025" and row["snippet"]["text"] == "03/04/2025"
    assert row["readings"] == ["2025-03-04", "2025-04-03"] and row["precision"] == "day" and row["kind"] == "date"
    assert api.get(f"{url}/mentions/next", group="da")["mention"]["id"] == row["id"]

    kept = api.review(url, row, action="keep_readings")
    assert kept["status"] == "open" and kept["decision"] is None and kept["open"]["outcome"] == "keep_readings"
    assert kept["open"]["reading"] == "" and kept["open"]["person"] is None
    api.review(url, row, status=409, action="keep_readings")
    [still] = api.rows(url, group="da", status="open")
    assert still["written"] == "03/04/2025" and still["readings"] == ["2025-03-04", "2025-04-03"]
    assert still["open"]["id"] == kept["open"]["id"] and still["decision"] is None
    assert api.groups(url)["da"]["pending"] == 0
    assert api.get(f"{url}/mentions/next", group="da") is None
    stored = MentionDecision.objects.get(pk=kept["open"]["id"])
    assert stored.anchor.quote == "03/04/2025" and stored.provenance["readings"] == ["2025-03-04", "2025-04-03"]

    api.review(url, row, status=400, action="date_reading", reading="2025-05-05")
    chosen = api.review(url, row, action="date_reading", reading="2025-04-03")
    assert chosen["status"] == "decided" and chosen["decision"]["reading"] == "2025-04-03"
    assert chosen["open"]["id"] == kept["open"]["id"]
    [final] = api.rows(url, group="da", status="decided")
    assert final["written"] == "03/04/2025" and final["readings"] == ["2025-03-04", "2025-04-03"]
    assert final["decision"]["reading"] == "2025-04-03" and final["open"]["outcome"] == "keep_readings"
    api.review(url, row, status=409, action="date_reading", reading="2025-03-04")
    assert_nothing_leaks(api, since)
