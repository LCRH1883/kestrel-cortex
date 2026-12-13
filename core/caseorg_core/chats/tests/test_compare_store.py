"""Saved comparisons and row reviews through the API: what is kept, what never changes, scope and the report."""

import csv
import io

import pytest

from caseorg_core.chats.compare_models import ChatComparison, ChatComparisonRow, ChatMatchReview

from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_compare_api import OURS, THEIRS, pair  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
BASE = "/api/proceedings/{}/chats/comparisons"


def save(client, a, b, code="C1", **params):
    return client.post(BASE.format(code), {"a": a, "b": b, **params}, format="json")


def one(client, cid, code="C1", **params):
    return client.get(f"{BASE.format(code)}/{cid}", params)


def review(client, cid, row, code="C1", **body):
    return client.post(f"{BASE.format(code)}/{cid}/rows/{row['id']}/review", body, format="json")


def row_of(d, side, seq):
    return next(r for r in d["rows"] if r[side] and r[side]["seq"] == seq)


def test_saving_keeps_rows_settings_and_the_readings(client, pair, user):
    a, b = pair
    live = client.get("/api/proceedings/C1/chats/compare", {"a": a, "b": b}).json()
    resp = save(client, a, b, note="First look")
    assert resp.status_code == 201, resp.content
    head = resp.json()
    assert head["settings"] == live["settings"] and head["note"] == "First look" and head["created_by"] == "tester"
    assert head["total"] == len(live["rows"]) and head["summary"]["counts"] == live["summary"]["counts"]
    c = ChatComparison.objects.get(pk=head["id"])
    assert c.run_a_id == source_for(a).current_run_id and c.engine_version == "compare-1"
    assert c.sides["a"]["generation"] == 1 and c.sides["a"]["file_sha256"] == live["a"]["file_sha256"]

    d = one(client, c.id).json()
    assert [(r["status"], r["a"], r["b"]) for r in d["rows"]] == [(r["status"], r["a"], r["b"]) for r in live["rows"]]
    assert row_of(d, "a", 6)["diff"] == row_of(live, "a", 6)["diff"]
    assert all(r["review"] is None and r["reviews"] == [] for r in d["rows"])
    stored = ChatComparisonRow.objects.get(comparison=c, a_seq=4)
    assert stored.status == "only_a" and stored.b_seq is None and len(stored.a_raw_sha256) == 64

    page = one(client, c.id, start=2, limit=3).json()
    assert [r["position"] for r in page["rows"]] == [2, 3, 4] and page["total"] == len(live["rows"])
    listed = client.get(BASE.format("C1")).json()["comparisons"]
    assert [x["id"] for x in listed] == [c.id] and listed[0]["reviewed"] == 0


def test_a_new_reading_of_a_chat_does_not_change_a_saved_comparison(client, pair):
    a, b = pair
    url = "/api/proceedings/C1/chats/compare"
    shown = client.get(url, {"a": a, "b": b}).json()
    assert shown["b"]["generation"] == 1
    snapshot = shown["snapshot"]
    cid = save(client, a, b, snapshot=snapshot).json()["id"]
    before = one(client, cid).json()
    # Read B again in another time zone: its current reading now has other times.
    resp = client.patch(f"{chat_base(b)}/settings", {"timezone": VAN}, format="json")
    assert resp.status_code == 200, resp.content
    assert process(source_for(b)).generation == 2
    live = client.get("/api/proceedings/C1/chats/compare", {"a": a, "b": b}).json()
    assert live["estimate"]["offset_seconds"] == 0
    assert live["b"]["generation"] == 2
    assert save(client, a, b, snapshot=snapshot).status_code == 409
    assert ChatComparison.objects.count() == 1
    assert client.get(url, {"a": a, "b": b, "snapshot": snapshot, "report": "csv"}).status_code == 409
    assert client.get(url, {"a": a, "b": b, "snapshot": live["snapshot"], "report": "csv"}).status_code == 200
    after = one(client, cid).json()
    assert after["rows"] == before["rows"] and after["settings"] == before["settings"]
    assert after["b"]["generation"] == 1 and after["settings"]["offset_seconds"] == -16 * 3600
    # Saving now is a new record of the new reading; the first one stays.
    second = save(client, a, b).json()
    assert second["id"] != cid and second["b"]["generation"] == 2
    assert ChatComparison.objects.get(pk=cid).run_b.generation == 1


def test_other_settings_make_a_new_comparison_and_saved_ones_are_never_edited(client, pair):
    a, b = pair
    first = save(client, a, b).json()
    second = save(client, a, b, offset=0, tolerance=60).json()
    assert second["id"] != first["id"] and second["settings"]["offset_from"] == "given"
    assert second["summary"]["counts"]["identical"] == 0 and first["summary"]["counts"]["identical"] == 6
    assert [x["id"] for x in client.get(BASE.format("C1")).json()["comparisons"]] == [second["id"], first["id"]]
    c = ChatComparison.objects.get(pk=first["id"])
    c.note = "changed"
    with pytest.raises(ValueError):
        c.save()
    with pytest.raises(ValueError):
        c.rows.first().delete()
    assert save(client, a, a).status_code == 400 and save(client, a, b, offset="nine").status_code == 400


def test_reviews_are_added_never_changed_and_the_newest_is_the_state(client, pair):
    a, b = pair
    cid = save(client, a, b).json()["id"]
    row = row_of(one(client, cid).json(), "a", 6)
    first = review(client, cid, row, decision="confirmed", note="Wording changed in their copy")
    assert first.status_code == 201, first.content
    assert first.json()["review"]["label"] == "Confirmed" and first.json()["review"]["by"] == "tester"
    second = review(client, cid, row, decision="rejected", note="On a second look, not the same message").json()
    assert [r["decision"] for r in second["reviews"]] == ["confirmed", "rejected"]
    assert second["review"]["decision"] == "rejected"
    again = row_of(one(client, cid).json(), "a", 6)
    assert again["review"]["note"].startswith("On a second look") and len(again["reviews"]) == 2
    assert again["status"] == "text_differs"  # what was found stays as found
    kept = ChatMatchReview.objects.filter(row_id=row["id"]).order_by("id").first()
    kept.note = "rewritten"
    with pytest.raises(ValueError):
        kept.save()
    with pytest.raises(ValueError):
        kept.delete()
    assert client.get(BASE.format("C1")).json()["comparisons"][0]["reviewed"] == 1
    assert review(client, cid, row, decision="maybe").status_code == 400
    assert review(client, cid, {"id": 999_999}, decision="confirmed").status_code == 404


def test_a_row_can_be_matched_by_hand_to_a_message_on_the_other_side(client, pair):
    a, b = pair
    cid = save(client, a, b).json()["id"]
    d = one(client, cid).json()
    only_a = row_of(d, "a", 4)
    assert only_a["status"] == "only_a" and only_a["b"] is None
    resp = review(client, cid, only_a, decision="rematched", target_side="b", target_seq=4, note="Same message")
    assert resp.status_code == 201, resp.content
    target = resp.json()["review"]["target"]
    stored = ChatMatchReview.objects.get(row_id=only_a["id"])
    assert target["side"] == "b" and target["seq"] == 4 and target["sha256"] == stored.target_raw_sha256
    assert target["text"] == "Message 5 about the lease keys" and resp.json()["review"]["label"] == "Matched by hand"
    # Not to its own side, not to a message that is not there, not to the one it already has.
    assert review(client, cid, only_a, decision="rematched", target_side="a", target_seq=2).status_code == 400
    assert review(client, cid, only_a, decision="rematched", target_side="b", target_seq=99).status_code == 400
    assert review(client, cid, only_a, decision="rematched", target_side="b").status_code == 400
    matched = row_of(d, "a", 6)
    same = review(client, cid, matched, decision="rematched", target_side="b", target_seq=matched["b"]["seq"])
    assert same.status_code == 400
    wrong = review(client, cid, matched, decision="rematched", target_side="b", target_seq=2, target_sha256="0" * 64)
    assert wrong.status_code == 400
    assert ChatMatchReview.objects.count() == 1


def test_another_proceeding_sees_nothing_and_saves_nothing(client, pair):
    a, b = pair
    assert save(client, a, b, code="C2").status_code == 404  # C2 can't see these chats
    assert ChatComparison.objects.count() == 0
    cid = save(client, a, b).json()["id"]
    row = one(client, cid).json()["rows"][0]
    assert client.get(BASE.format("C2")).json()["comparisons"] == []
    assert one(client, cid, code="C2").status_code == 404
    assert client.get(f"{BASE.format('C2')}/{cid}/report").status_code == 404
    assert review(client, cid, row, code="C2", decision="confirmed").status_code == 404
    assert ChatMatchReview.objects.count() == 0
    # A row of another comparison is not reviewed through this one.
    other = save(client, a, b, offset=0).json()["id"]
    assert review(client, other, row, decision="confirmed").status_code == 404
    assert one(client, 999_999).status_code == 404


def test_the_report_of_a_saved_comparison_carries_the_reviews(client, pair):
    a, b = pair
    cid = save(client, a, b).json()["id"]
    d = one(client, cid).json()
    review(client, cid, row_of(d, "a", 4), decision="rematched", target_side="b", target_seq=4, note="=same")
    review(client, cid, row_of(d, "a", 1), decision="rejected", note="Not the same message")
    resp = client.get(f"{BASE.format('C1')}/{cid}/report")
    assert resp.status_code == 200 and resp["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(resp.content.decode())))
    assert rows[0][6:8] == ["saved comparison", str(cid)] and rows[1][0] == "# A"
    head = rows[3]
    body = {r[0] + r[1]: dict(zip(head, r)) for r in rows[4:]}
    assert body["Only in A4"]["review"] == "Matched by hand" and body["Only in A4"]["review_note"] == "'=same"
    assert body["Only in A4"]["matched_by_hand_to"].startswith("B message 4 sha256 ")
    assert body["Only in A4"]["reviewed_by"] == "tester"
    assert body["Text differs6"]["review"] == "Not reviewed"
    assert body["Identical1"]["review"] == "Rejected"  # a reviewed row is listed even when it was identical
    assert len(body) == 3
    # The on-request report is as before: no review columns.
    live = list(csv.reader(io.StringIO(
        client.get("/api/proceedings/C1/chats/compare", {"a": a, "b": b, "report": "csv"}).content.decode())))
    assert "review" not in live[3] and len(live[0]) == 6
