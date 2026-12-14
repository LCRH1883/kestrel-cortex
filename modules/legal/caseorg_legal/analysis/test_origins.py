"""Source origins.

Seeded C1 fixture (analysis.seed.seed_key_events): EV-0093 memo; EV-0094 forward email attaching it as EV-0095
(identical bytes); EV-0096 printed fax copy (different bytes); EV-0097 reply quoting EV-0094.
SO1 reviewed {EV-0093, EV-0096}; SO2 proposed {EV-0094, EV-0097}. P7 cites EV-0093, EV-0095 and EV-0096.
"""

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.services import visible_uses
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem, UseGrant

from . import seed as analysis_seed
from .models import SourceOriginGroup, SourceOriginMember
from .services.origins import count_sources

URL = "/api/proceedings/{code}/analysis/source-origins"
NOT_FOUND = {"detail": "No such record in this proceeding."}


@pytest.fixture
def ow(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    world["items"] = {i.label: i for i in EvidenceItem.objects.filter(label__in=[
        "EV-0093", "EV-0094", "EV-0095", "EV-0096", "EV-0097"])}
    return world


def _c1():
    return Proceeding.objects.get(code="C1")


def _p7_uses(c1, labels=None):
    uses = [u for u in visible_uses(c1) if u.proposition_id and u.proposition.local_id == "P7"]
    if labels is not None:
        uses = [u for u in uses if u.anchor.version.evidence_item.label in labels]
    return uses


def test_duplicate_native_email_attachment_counts_once(ow):
    c1 = _c1()
    assert ow["items"]["EV-0095"].versions.get().blob_id == ow["items"]["EV-0093"].versions.get().blob_id
    two = count_sources(c1, uses=_p7_uses(c1, {"EV-0093", "EV-0095"}))
    assert (two["occurrences"], two["items"], two["origins"], two["supporting_origins"]) == (2, 2, 1, 1)
    # The printed copy (other bytes) joins through reviewed SO1: origins stay 1.
    three = count_sources(_c1(), uses=_p7_uses(c1))
    assert (three["occurrences"], three["items"], three["origins"], three["unreviewed_candidates"]) == (3, 3, 1, 0)
    # Bare anchors (account citations) count as occurrences and origins, without a direction.
    anchors = [u.anchor for u in _p7_uses(c1)]
    mixed = count_sources(_c1(), anchors=anchors)
    assert (mixed["occurrences"], mixed["origins"], mixed["supporting_origins"]) == (3, 1, 0)
    assert count_sources(_c1())["occurrences"] == 0
    # Nothing was merged or hidden: three items, three uses.
    assert len(_p7_uses(c1)) == 3


def test_list_groups_and_candidates(ow):
    body = ow["client"].get(URL.format(code="C1")).json()
    groups = {g["local_id"]: g for g in body["groups"]}
    assert groups["SO1"]["review_status"] == "reviewed" and groups["SO1"]["review_label"] == "Reviewed: one origin"
    assert {m["item"]["label"] for m in groups["SO1"]["members"]} == {"EV-0093", "EV-0096"}
    assert {m["item"]["label"]: m["occurrences"] for m in groups["SO1"]["members"]} == {"EV-0093": 1, "EV-0096": 1}
    assert groups["SO2"]["review_status"] == "proposed"
    cands = {c["key"]: c for c in body["candidates"]}
    memo = ow["items"]["EV-0093"].versions.get().blob_id
    same = cands[f"bytes:{memo}"]
    assert same["reason"] == "identical_bytes" and same["counted_once"] is True
    assert {i["label"] for i in same["items"]} == {"EV-0093", "EV-0095"}
    quote = [c for c in body["candidates"] if c["reason"] == "quoted_message"
             and {i["label"] for i in c["items"]} == {"EV-0094", "EV-0097"}]
    assert len(quote) == 1 and quote[0]["counted_once"] is False and quote[0]["group"] == "SO2"
    assert quote[0]["group_status"] == "proposed"


def test_proposed_and_independent_groups_do_not_merge(ow):
    client = ow["client"]
    so1 = client.get(URL.format(code="C1") + "/SO1").json()
    resp = client.patch(URL.format(code="C1") + "/SO1", {"revision": so1["revision"], "review_status": "proposed"},
                        format="json")
    assert resp.status_code == 200 and resp.json()["revision"] == so1["revision"] + 1
    counts = count_sources(_c1(), uses=_p7_uses(_c1()))
    assert counts["origins"] == 2 and counts["unreviewed_candidates"] == 1
    resp = client.patch(URL.format(code="C1") + "/SO1", {"revision": so1["revision"] + 1,
                                                          "review_status": "independent"}, format="json")
    assert resp.status_code == 200
    counts = count_sources(_c1(), uses=_p7_uses(_c1()))
    assert counts["origins"] == 2 and counts["unreviewed_candidates"] == 0
    # The matrix carries origins next to distinct_sources.
    m = client.get("/api/proceedings/C1/analysis/issue-matrix?claim=A12").json()
    p7 = next(p["proposition"] for e in m["claims"][0]["elements"] for p in e["propositions"]
              if p["proposition"]["local_id"] == "P7")
    assert p7["counts"]["supports"] == {"uses": 3, "distinct_sources": 2, "origins": 2}


def test_matrix_counts_reviewed_group_once(ow):
    m = ow["client"].get("/api/proceedings/C1/analysis/issue-matrix?claim=A12").json()
    p7 = next(p["proposition"] for e in m["claims"][0]["elements"] for p in e["propositions"]
              if p["proposition"]["local_id"] == "P7")
    assert p7["counts"]["supports"] == {"uses": 3, "distinct_sources": 2, "origins": 1}


def test_hidden_member_never_counted_or_listed(ow):
    client = ow["client"]
    printed = ow["items"]["EV-0096"]
    UseGrant.objects.filter(acquisition__evidence_item=printed, proceeding__code="C1").update(
        status=UseGrant.Status.REVOKED)
    body = client.get(URL.format(code="C1")).json()
    so1 = next(g for g in body["groups"] if g["local_id"] == "SO1")
    assert [m["item"]["label"] for m in so1["members"]] == ["EV-0093"]
    assert all("EV-0096" not in [i["label"] for i in c["items"]] for c in body["candidates"])
    counts = count_sources(_c1(), uses=_p7_uses(_c1()))
    assert (counts["occurrences"], counts["items"], counts["origins"]) == (2, 2, 1)
    # Not addressable either; the member row is kept, not deleted.
    member = SourceOriginMember.objects.get(group__local_id="SO1", evidence_item=printed)
    resp = client.delete(f"/api/proceedings/C1/analysis/source-origin-members/{member.id}")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    assert SourceOriginMember.objects.filter(id=member.id).exists()
    # Adding a hidden item answers the generic 404.
    resp = client.post(URL.format(code="C1") + "/SO2/members", {"item_id": printed.id}, format="json")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND


def test_one_reviewed_group_per_item(ow):
    client = ow["client"]
    memo, forward = ow["items"]["EV-0093"], ow["items"]["EV-0094"]
    resp = client.post(URL.format(code="C1"), {"label": "Again", "review_status": "reviewed",
                                                "item_ids": [memo.id, forward.id]}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "already_grouped" and "SO1" in resp.json()["detail"]
    # A proposed group may share the item; making it reviewed is refused.
    so2 = client.get(URL.format(code="C1") + "/SO2").json()
    resp = client.post(URL.format(code="C1") + "/SO2/members", {"item_id": memo.id, "revision": so2["revision"]},
                       format="json")
    assert resp.status_code == 201 and resp.json()["revision"] == so2["revision"] + 1
    resp = client.patch(URL.format(code="C1") + "/SO2", {"revision": so2["revision"] + 1,
                                                          "review_status": "reviewed"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "already_grouped"
    assert SourceOriginGroup.objects.get(proceeding__code="C1", local_id="SO2").review_status == "proposed"


def test_create_update_delete_and_stale_revision(ow):
    client = ow["client"]
    forward, reply = ow["items"]["EV-0094"], ow["items"]["EV-0097"]
    resp = client.post(URL.format(code="C1"), {"label": "Thread copies", "basis": "Same thread",
                                                "item_ids": [forward.id, reply.id]}, format="json")
    assert resp.status_code == 201, resp.content
    group = resp.json()
    assert group["local_id"] == "SO3" and group["review_status"] == "proposed" and group["revision"] == 1
    url = URL.format(code="C1") + "/SO3"
    resp = client.patch(url, {"revision": 1, "label": "Thread copies (checked)"}, format="json")
    assert resp.status_code == 200 and resp.json()["revision"] == 2
    resp = client.patch(url, {"revision": 1, "label": "Lost update"}, format="json")
    assert resp.status_code == 409 and resp.json()["code"] == "stale_revision"
    assert client.patch(url, {"label": "No revision"}, format="json").status_code == 400
    member = client.get(url).json()["members"][0]
    resp_member = client.delete(f"/api/proceedings/C1/analysis/source-origin-members/{member['id']}")
    assert resp_member.status_code == 200 and resp_member.json()["revision"] == 3
    assert len(resp_member.json()["members"]) == 1
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    # Items and uses are untouched by grouping and ungrouping.
    assert EvidenceItem.objects.filter(id__in=[forward.id, reply.id]).count() == 2
    assert client.post(URL.format(code="C1"), {"label": "Empty", "item_ids": []}, format="json").status_code == 400


def test_foreign_ids_answer_generic_404(ow):
    client = ow["client"]
    memo = ow["items"]["EV-0093"]
    assert client.get(URL.format(code="C2") + "/SO1").json() == NOT_FOUND
    assert client.get(URL.format(code="C2")).json()["groups"] == []
    resp = client.post(URL.format(code="C2"), {"label": "x", "item_ids": [memo.id]}, format="json")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    resp = client.post(URL.format(code="C1"), {"label": "x", "item_ids": [999999]}, format="json")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
    member = SourceOriginMember.objects.filter(group__local_id="SO1").first()
    assert client.delete(f"/api/proceedings/C2/analysis/source-origin-members/{member.id}").status_code == 404
    assert client.patch(URL.format(code="C2") + "/SO1", {"revision": 1, "label": "x"},
                        format="json").status_code == 404
    raw = str(client.get(URL.format(code="C2")).json())
    for c1_only in ("EV-0093", "EV-0095", "SO1"):
        assert c1_only not in raw


def test_add_member_picker_search_finds_any_visible_item(ow):
    """"Add member" searches the case's evidence (scoped search, evidence items only), not just known items."""
    from caseorg_core.documents import scope

    client = ow["client"]
    c1 = _c1()
    body = client.get(URL.format(code="C1")).json()
    known = {m["item"]["id"] for g in body["groups"] for m in g["members"]}
    known |= {i["id"] for c in body["candidates"] for i in c["items"]}
    other = scope.visible_items(c1).exclude(id__in=known).order_by("label").first()
    assert other is not None
    found = client.get("/api/proceedings/C1/search", {"q": other.label, "kinds": "evidence_item"}).json()
    assert f"item:{other.id}" in [r["key"] for r in found["results"]]
    assert {r["kind"] for r in found["results"]} == {"evidence_item"}
    so2 = client.get(URL.format(code="C1") + "/SO2").json()
    resp = client.post(URL.format(code="C1") + "/SO2/members", {"item_id": other.id, "revision": so2["revision"]},
                       format="json")
    assert resp.status_code == 201 and other.label in [m["item"]["label"] for m in resp.json()["members"]]
    # An item this case may not see is neither offered by the search nor accepted by the server.
    UseGrant.objects.filter(acquisition__evidence_item=other, proceeding=c1).update(status=UseGrant.Status.REVOKED)
    found = client.get("/api/proceedings/C1/search", {"q": other.label, "kinds": "evidence_item"}).json()
    assert f"item:{other.id}" not in [r["key"] for r in found["results"]]
    resp = client.post(URL.format(code="C1") + "/SO1/members", {"item_id": other.id}, format="json")
    assert resp.status_code == 404 and resp.json() == NOT_FOUND
