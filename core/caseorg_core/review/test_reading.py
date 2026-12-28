"""Reading progress (pages seen) and bookmarks: computation, scope and CRUD."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.review import reading
from caseorg_core.review.models import PageView, ReaderBookmark
from caseorg_core.sync import registry

PAGES = [(f"Synthetic page {n}.", "text") for n in range(1, 5)]  # four pages


@pytest.fixture
def setup(db, client):
    user = get_user_model().objects.create_user("reader", password="pw")
    client.force_login(user)
    case = Proceeding.objects.create(code="RDA", title="A", is_synthetic=True)
    other = Proceeding.objects.create(code="RDB", title="B", is_synthetic=True)
    item, version, _ = make_source(user, case, "EV-RD-1", PAGES)
    make_source(user, other, "EV-RD-2", PAGES)  # visible only in the other case
    return client, user, case, item, version


def _url(case, label="EV-RD-1", number=1, tail="reading-progress"):
    return f"/api/proceedings/{case.code}/evidence/{label}/versions/{number}/{tail}"


# --------------------------------------------------------------------------- computation


def test_progress_reaches_100_only_when_every_page_was_seen():
    assert reading.progress([], 4) == 0
    assert reading.progress([1, 2, 3], 4) == 75
    assert reading.progress([1, 2, 3, 4], 4) == 100
    # 199 of 200 pages rounds down, never up to 100
    assert reading.progress(list(range(1, 200)), 200) == 99
    # pages outside the document and repeats never count
    assert reading.progress([1, 1, 2, 3, 9], 4) == 75
    assert reading.progress([1, 2], None) is None


def test_clean_pages_keeps_whole_pages_in_range_once():
    assert reading.clean_pages([3, 1, 3, 0, -2, 7, "2", 2.5, True, None], 4) == [1, 3]


def test_recording_merges_batches_and_moves_the_resume_point(setup):
    _client, user, _case, _item, version = setup
    first = reading.record(user, version, [1, 2])
    assert (first["pages_seen"], first["percent"], first["last_page"]) == (2, 50, 2)
    again = reading.record(user, version, [2, 3, 99], last_page=3)
    assert again["seen"] == [1, 2, 3] and again["last_page"] == 3 and not again["complete"]
    done = reading.record(user, version, [4], last_page=1)
    assert done["percent"] == 100 and done["complete"] and done["last_page"] == 1
    assert PageView.objects.count() == 1


# --------------------------------------------------------------------------- API and scope


def test_api_records_and_reports_progress(setup):
    client, _user, case, _item, _version = setup
    res = client.post(_url(case), {"pages": [1, 2, 3], "last_page": 3}, content_type="application/json")
    assert res.status_code == 200, res.content
    assert res.json()["percent"] == 75
    assert client.get(_url(case)).json()["seen"] == [1, 2, 3]
    listing = client.get(f"/api/proceedings/{case.code}/reading-progress").json()["items"]
    assert [(r["label"], r["percent"], r["last_page"]) for r in listing] == [("EV-RD-1", 75, 3)]
    resume = client.get(f"/api/proceedings/{case.code}/reading-progress?part_read=1").json()["items"]
    assert [r["label"] for r in resume] == ["EV-RD-1"]
    client.post(_url(case), {"pages": [4]}, content_type="application/json")
    assert client.get(f"/api/proceedings/{case.code}/reading-progress?part_read=1").json()["items"] == []


def test_api_refuses_items_not_permitted_in_the_case(setup):
    client, _user, case, _item, _version = setup
    assert client.post(_url(case, "EV-RD-2"), {"pages": [1]}, content_type="application/json").status_code == 404
    assert client.get(_url(case, "EV-RD-2", tail="bookmarks")).status_code == 404
    rows = client.get(f"/api/proceedings/{case.code}/reading-progress?labels=EV-RD-1,EV-RD-2").json()["items"]
    assert [r["label"] for r in rows] == ["EV-RD-1"]  # the other case's item is not even named
    assert not PageView.objects.exists()


def test_progress_is_personal(setup):
    client, user, case, _item, version = setup
    reading.record(user, version, [1, 2, 3, 4])
    other = get_user_model().objects.create_user("colleague", password="pw")
    client.force_login(other)
    assert client.get(f"/api/proceedings/{case.code}/reading-progress").json()["items"] == []
    assert client.get(_url(case)).json()["pages_seen"] == 0


def test_bad_batches_are_refused(setup):
    client, _user, case, _item, _version = setup
    assert client.post(_url(case), {"pages": "1,2"}, content_type="application/json").status_code == 400
    too_many = list(range(1, reading.MAX_BATCH + 2))
    assert client.post(_url(case), {"pages": too_many}, content_type="application/json").status_code == 400


# --------------------------------------------------------------------------- bookmarks


def test_bookmarks_add_rename_nest_and_delete(setup):
    client, _user, case, _item, _version = setup
    url = _url(case, tail="bookmarks")
    top = client.post(url, {"title": "Terms", "page": 2}, content_type="application/json")
    assert top.status_code == 201, top.content
    top_id = top.json()["id"]
    child = client.post(url, {"title": "Notice", "page": 3, "parent": top_id}, content_type="application/json").json()
    grand = client.post(url, {"title": "Deadline", "page": 3, "parent": child["id"]},
                        content_type="application/json").json()
    # a fourth level is refused
    too_deep = client.post(url, {"title": "Too deep", "page": 4, "parent": grand["id"]},
                           content_type="application/json")
    assert too_deep.status_code == 400 and "3 levels" in too_deep.json()["detail"]
    # a page outside the document and an empty name are refused
    assert client.post(url, {"title": "X", "page": 9}, content_type="application/json").status_code == 400
    assert client.post(url, {"title": "  ", "page": 1}, content_type="application/json").status_code == 400

    renamed = client.patch(f"{url}/{child['id']}", {"title": "Notice period"}, content_type="application/json")
    assert renamed.status_code == 200 and renamed.json()["title"] == "Notice period"
    # a bookmark cannot move inside its own child
    loop = client.patch(f"{url}/{top_id}", {"parent": grand["id"]}, content_type="application/json")
    assert loop.status_code == 400

    listed = client.get(url).json()["bookmarks"]
    assert {b["title"] for b in listed} == {"Terms", "Notice period", "Deadline"}

    gone = client.delete(f"{url}/{top_id}")
    assert gone.status_code == 200 and gone.json()["deleted"] == 3
    assert client.get(url).json()["bookmarks"] == []
    assert ReaderBookmark.objects.filter(deleted_at__isnull=False).count() == 3  # tombstoned for sync


def test_bookmarks_are_personal(setup):
    client, user, case, _item, version = setup
    mine = ReaderBookmark.objects.create(user=user, version=version, title="Mine", page=1)
    other = get_user_model().objects.create_user("colleague2", password="pw")
    client.force_login(other)
    url = _url(case, tail="bookmarks")
    assert client.get(url).json()["bookmarks"] == []
    assert client.patch(f"{url}/{mine.id}", {"title": "Theirs"}, content_type="application/json").status_code == 404
    assert client.delete(f"{url}/{mine.id}").status_code == 404


def test_reading_models_are_personal_in_sync():
    assert registry.REGISTRY["review.PageView"] == registry.MUTABLE
    assert registry.PERSONAL_FIELDS["review.PageView"] == "user"
    assert registry.PERSONAL_FIELDS["review.ReaderBookmark"] == "user"
    assert registry.TOMBSTONE_FIELDS["review.ReaderBookmark"] == "deleted_at"
