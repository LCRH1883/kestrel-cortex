"""Comparing two chats of a case through the API: scope, the proposed offset, statuses and the report."""

import csv
import io

import pytest

from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
NB = " "
LINES = [f"2024-10-13, {h}:{m:02d}{NB}a.m. - {'Alex Doe' if n % 2 else 'Sam Lee'}: Message {n} about the lease keys"
         for n, (h, m) in enumerate([(9, 0), (9, 5), (9, 10), (9, 15), (9, 20), (9, 25), (9, 30), (9, 35)], 1)]
OURS = "\n".join(LINES) + "\n"
THEIRS = "\n".join(LINES[:3] + LINES[4:5] + [LINES[5].replace("lease keys", "car keys")] + LINES[6:]) + "\n"


@pytest.fixture
def pair(client):
    a = upload(client, OURS, name="ours.txt", timezone=VAN)
    b = upload(client, THEIRS, name="theirs.txt", timezone="Asia/Seoul")  # same clock text, read in another zone
    for r in (a, b):
        process(source_for(r["label"]))
    return a["label"], b["label"]


def get(client, a, b, code="C1", **params):
    return client.get(f"/api/proceedings/{code}/chats/compare", {"a": a, "b": b, **params})


def test_compare_finds_the_offset_and_the_differences(client, pair):
    a, b = pair
    resp = get(client, a, b)
    assert resp.status_code == 200, resp.content
    d = resp.json()
    assert d["estimate"]["offset_seconds"] == -16 * 3600 and d["settings"]["offset_from"] == "estimate"
    status = {r["a"]["seq"]: r["status"] for r in d["rows"] if r["a"]}
    assert status[4] == "only_a" and status[6] == "text_differs" and status[1] == "identical"
    assert d["summary"]["counts"]["identical"] == 6
    row6 = next(r for r in d["rows"] if r["a"] and r["a"]["seq"] == 6)
    assert ["insert", "car"] in row6["diff"] and row6["b"]["lines"] == [5, 5]
    # Without the offset, everything matched is "time differs".
    zero = get(client, a, b, offset=0, tolerance=60).json()
    assert zero["summary"]["counts"]["identical"] == 0 and zero["settings"]["offset_from"] == "given"


def test_the_report_lists_every_difference_with_lines_and_hashes(client, pair):
    a, b = pair
    resp = get(client, a, b, report="csv")
    assert resp.status_code == 200 and resp["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(resp.content.decode())))
    assert rows[1][0] == "# A" and len(rows[1][4]) == 64
    assert rows[1][5:] == ["reading", "1", "timezone", VAN]
    body = [r for r in rows[4:] if r]
    assert sorted(r[0] for r in body) == ["Only in A", "Text differs"]
    only = next(r for r in body if r[0] == "Only in A")
    assert only[1] == "4" and only[2] == "4-4" and only[7] == ""


def test_scope_and_bad_requests(client, pair):
    a, b = pair
    assert get(client, a, b, code="C2").status_code == 404  # C2 can't see these chats
    assert get(client, a, a).status_code == 400
    assert get(client, a, b, offset="nine").status_code == 400
