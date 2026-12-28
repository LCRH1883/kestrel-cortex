"""Binder desk fixture: EV-0042 in three matters, two editions."""

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_legal.binders import seed as binders_seed
from caseorg_legal.binders import services
from caseorg_legal.binders.models import BinderEdition, BinderLeaf, BinderPlacement
from caseorg_core.cases import extensions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import seed as documents_seed
from caseorg_core.documents.models import EvidenceItem, UseGrant

PASSWORD = "a-long-test-password"


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.get(username="tester")
    documents_seed.seed(user)
    binders_seed.seed(user)
    client = APIClient()
    assert client.login(username="tester", password=PASSWORD)
    procs = {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"])}
    return {"user": user, "client": client, **procs, "ev42": EvidenceItem.objects.get(proceeding=procs["C1"], label="EV-0042"),
            "c2_ev42": EvidenceItem.objects.get(proceeding=procs["C2"], label="EV-0042")}


def coords(result):
    return sorted((c["edition"], c["volume"], c["tab"], c["leaf"]) for c in result["candidates"])


def c1_edition(number):
    return BinderEdition.objects.get(binder__proceeding__code="C1", binder__title="Trial record", number=number)


# ------------------------------------------------------------------ forward


@pytest.mark.parametrize("query", ["C1-D017", "EV-0042", "c1 d017", "C1–D017", "ev42", "EV0042", "Exhibit 12"])
def test_forward_c1_finds_page_5_in_both_editions(world, query):
    r = services.resolve(world["C1"], query)
    assert r["kind"] == "forward"
    assert r["interpretation"] == "PDF page"
    assert r["item"]["label"] == "EV-0042"
    page5 = [c for c in r["candidates"] if c["source_page"] == 5]
    assert sorted((c["edition"], c["leaf"]) for c in page5) == [(1, 143), (2, 157)]
    # The cited passage on page 5 is listed first.
    assert {r["candidates"][0]["leaf"], r["candidates"][1]["leaf"]} == {143, 157}
    assert all(c["alias"] == "C1-D017" for c in r["candidates"])


def test_forward_with_page_narrows_to_that_pdf_page(world):
    r = services.resolve(world["C1"], "C1-D017 v1 p 5")
    assert coords(r) == [(1, 2, "7", 143), (2, 2, "7", 157)]
    assert all(c["interpretation"] == "PDF page" and c["source_page"] == 5 for c in r["candidates"])


def test_c2_alias_and_placement(world):
    r = services.resolve(world["C2"], "C2-R009 page 5")
    assert r["kind"] == "forward"
    assert coords(r) == [(1, 1, "12", 88)]
    assert r["candidates"][0]["alias"] == "C2-R009"


def test_c3_has_no_placement_and_says_so(world):
    r = services.resolve(world["C3"], "C3-D026")
    assert r["kind"] == "forward"
    assert r["item"]["label"] == "EV-0042"
    assert r["candidates"] == []
    assert "No binder placement" in r["message"]
    assert [a["label"] for a in r["item"]["aliases"]] == ["C3-D026"]


# ------------------------------------------------------------------ reverse


@pytest.mark.parametrize(
    "query",
    [
        "edition 1 vol 2 tab 7 leaf 143",
        "Edition 1, Volume 2, Tab 7, Leaf 143",
        "ed. 1 vol. 2 tab 7 leaf 143",
        "E1/V2/T7/143",
        "1-2-7-143",
        "1—2—7—143",
    ],
)
def test_reverse_edition_1_leaf_143_is_page_5(world, query):
    r = services.resolve(world["C1"], query)
    assert r["kind"] == "reverse", r
    (c,) = r["candidates"]
    assert (c["label"], c["version"], c["source_page"]) == ("EV-0042", 1, 5)
    assert (c["edition"], c["volume"], c["tab"], c["leaf"]) == (1, 2, "7", 143)
    assert c["alias"] == "C1-D017"
    assert r["interpretation"] == c["interpretation"] == "physical leaf"
    assert c["printed_label"] == "5"


@pytest.mark.parametrize("query", ["vol 2 tab 7 p 143", "V2/T7/143", "2-7-143", "leaf 143", "vol 2 tab 7 leaf 143"])
def test_reverse_without_edition(world, query):
    r = services.resolve(world["C1"], query)
    assert coords(r) == [(1, 2, "7", 143)]
    assert r["candidates"][0]["source_page"] == 5


def test_c2_tab_12_leaf_88(world):
    for query in ("tab 12 leaf 88", "tab 12 page 88", "V1/T12/88"):
        r = services.resolve(world["C2"], query)
        assert r["kind"] == "reverse", query
        (c,) = r["candidates"]
        assert (c["label"], c["source_page"], c["alias"], c["leaf"]) == ("EV-0042", 5, "C2-R009", 88)
        assert c["interpretation"] == "physical leaf"


def test_printed_label_ambiguity_returns_every_candidate(world):
    r = services.resolve(world["C1"], "vol 2 printed page 1")
    assert r["kind"] == "ambiguous"
    assert r["interpretation"] == "printed page label"
    # Tab 6 and tab 7 each start at printed page 1, in both editions.
    assert coords(r) == [(1, 2, "6", 136), (1, 2, "7", 139), (2, 2, "6", 149), (2, 2, "7", 153)]
    labels = {(c["tab"], c["label"], c["source_page"]) for c in r["candidates"]}
    assert labels == {("6", "EV-0043", 1), ("7", "EV-0042", 1)}


def test_bare_page_number_is_labelled_per_candidate(world):
    r = services.resolve(world["C1"], "tab 7 page 3")
    assert r["kind"] == "ambiguous"
    assert {c["interpretation"] for c in r["candidates"]} == {"printed page label"}
    assert coords(r) == [(1, 2, "7", 141), (2, 2, "7", 155)]


def test_cover_and_insert_leaves_resolve_without_evidence(world):
    r = services.resolve(world["C1"], "edition 2 vol 2 leaf 151")
    (c,) = r["candidates"]
    assert c["leaf_kind"] == "insert" and c["label"] is None
    r = services.resolve(world["C1"], "edition 1 vol 2 leaf 138")
    assert r["candidates"][0]["leaf_kind"] == "cover"


def test_unknown_location_is_none(world):
    assert services.resolve(world["C1"], "vol 9 tab 1 leaf 1")["kind"] == "none"
    assert services.resolve(world["C1"], "completely unrelated words")["kind"] == "none"
    assert services.resolve(world["C1"], "")["kind"] == "none"


# ------------------------------------------------------------------ parsing


@pytest.mark.parametrize(
    "text,expected",
    [
        ("vol 2 tab 7 p 143", dict(volume=2, tab="7", page=143)),
        ("V2/T7/143", dict(volume=2, tab="7", leaf=143)),
        ("v2 / t7 / 143", dict(volume=2, tab="7", leaf=143)),
        ("2-7-143", dict(volume=2, tab="7", leaf=143)),
        ("2–7–143", dict(volume=2, tab="7", leaf=143)),
        ("tab 12 page 88", dict(tab="12", page=88)),
        ("leaf 143", dict(leaf=143)),
        ("edition 1 vol 2 tab 7 leaf 143", dict(edition=1, volume=2, tab="7", leaf=143)),
        ("Edition 1, Volume 2, Tab 7, Leaf 143", dict(edition=1, volume=2, tab="7", leaf=143)),
        ("vol 2 tab 7 printed page 5", dict(volume=2, tab="7", printed="5")),
        ("tab A label iv", dict(tab="a", printed="iv")),
        ("binder leaf 88", dict(leaf=88)),
        ("143", dict(page=143)),
    ],
)
def test_parse_location(text, expected):
    full = {"edition": None, "volume": None, "tab": None, "leaf": None, "printed": None, "page": None, **expected}
    assert services._parse_location(services.normalize(text)) == full


@pytest.mark.parametrize("text", ["hello world", "vol 2 vol 3", "leaf 1 leaf 2", "tab 7 leaf 143 xyz"])
def test_parse_location_rejects_garbage(text):
    assert services._parse_location(services.normalize(text)) is None


# ------------------------------------------------------------------ editions


def test_frozen_edition_rejects_edits_in_service_api_and_database(world):
    ed1 = c1_edition(1)
    assert ed1.is_frozen and len(ed1.manifest_sha256) == 64
    with pytest.raises(services.FrozenEditionError):
        services.add_leaves(ed1, volume=3, tab="1", leaf_start=1, kind="blank")
    with pytest.raises(services.FrozenEditionError):
        services.freeze(ed1, world["user"])
    resp = world["client"].post(
        f"/api/proceedings/C1/binder-editions/{ed1.id}/leaves",
        {"volume": 3, "tab": "1", "leaf_start": 1, "kind": "blank"}, format="json",
    )
    assert resp.status_code == 409
    leaf = ed1.leaves.get(volume=2, leaf=143)
    resp = world["client"].delete(f"/api/proceedings/C1/binder-editions/{ed1.id}/leaves/{leaf.id}")
    assert resp.status_code == 409
    # The database refuses too, even if a caller bypasses the service.
    for attempt in (
        lambda: BinderLeaf.objects.filter(pk=leaf.pk).update(source_page=4),
        lambda: BinderLeaf.objects.create(edition=ed1, volume=3, tab="1", leaf=1, kind="blank"),
        lambda: BinderPlacement.objects.filter(edition=ed1).delete(),
        lambda: BinderEdition.objects.filter(pk=ed1.pk).update(print_settings={"paper": "a4"}),
        lambda: BinderEdition.objects.filter(pk=ed1.pk).delete(),
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            attempt()
    leaf.refresh_from_db()
    assert leaf.source_page == 5


def test_edition_1_still_resolves_after_later_editions(world):
    ed1 = c1_edition(1)
    before = ed1.manifest_sha256
    # A third edition copied from edition 2 and remapped does not disturb edition 1.
    ed3 = services.new_edition(ed1.binder, copy_from=c1_edition(2))
    assert ed3.number == 3 and ed3.leaves.count() == c1_edition(2).leaves.count()
    services.delete_leaf(ed3, ed3.leaves.get(volume=2, leaf=157))
    services.add_leaves(ed3, volume=2, tab="7", leaf_start=160, version=c1_edition(1).leaves.get(leaf=143).version,
                        page_start=5, printed_label="5")
    services.freeze(ed3, world["user"])
    r = services.resolve(world["C1"], "C1-D017 p5")
    assert coords(r) == [(1, 2, "7", 143), (2, 2, "7", 157), (3, 2, "7", 160)]
    assert services.resolve(world["C1"], "edition 1 vol 2 tab 7 leaf 143")["candidates"][0]["source_page"] == 5
    ed1.refresh_from_db()
    assert ed1.manifest_sha256 == before


def test_manifest_is_deterministic_and_complete(world):
    ed1 = c1_edition(1)
    rebuilt = services.build_manifest(ed1)
    assert rebuilt == ed1.manifest
    assert services.manifest_sha256(rebuilt) == ed1.manifest_sha256
    leaf143 = next(r for r in rebuilt["leaves"] if r["leaf"] == 143)
    assert leaf143["evidence_label"] == "EV-0042" and leaf143["source_page"] == 5
    assert len(leaf143["blob_sha256"]) == 64
    assert rebuilt["binder"]["audience"] == "private"
    assert [r["leaf"] for r in rebuilt["leaves"]] == sorted(r["leaf"] for r in rebuilt["leaves"])


# ------------------------------------------------------------------ scope


def test_other_proceeding_cannot_reach_c1_binder_or_alias(world):
    c2 = world["C2"]
    assert services.resolve(c2, "C1-D017")["kind"] == "none"
    assert services.resolve(c2, "leaf 143")["kind"] == "none"
    assert services.resolve(c2, "edition 2 vol 2 tab 7 leaf 157")["kind"] == "none"
    client = world["client"]
    ed1 = c1_edition(1)
    for url in (f"binder-editions/{ed1.id}", f"binder-editions/{ed1.id}/index", f"binder-editions/{ed1.id}/manifest"):
        assert client.get(f"/api/proceedings/C2/{url}").status_code == 404
    assert client.post(f"/api/proceedings/C2/binder-editions/{ed1.id}/freeze").status_code == 404
    assert client.get("/api/proceedings/C2/binders/resolve", {"q": "C1-D017"}).json()["kind"] == "none"
    assert "Trial record" not in str(client.get("/api/proceedings/C2/binders").json())


def test_restricted_item_never_resolves_elsewhere(world):
    # EV-0901 is restricted to C3: no alias may be created for it in C1.
    resp = world["client"].post("/api/proceedings/C1/aliases",
                                {"label": "C1-X1", "evidence_label": "EV-0901"}, format="json")
    assert resp.status_code == 404
    assert services.resolve(world["C1"], "EV-0901")["kind"] == "none"


def test_revoked_grant_removes_placements(world):
    c1, ev42 = world["C1"], world["ev42"]
    version = ev42.versions.get(number=1)
    assert len(services.placements_for(c1, version, 5)) == 2
    UseGrant.objects.filter(proceeding=c1, acquisition__evidence_item=ev42).update(status=UseGrant.Status.REVOKED)
    assert services.placements_for(c1, version, 5) == []
    assert services.aliases_for(c1, ev42) == []
    assert services.resolve(c1, "vol 2 tab 7 leaf 143")["kind"] == "none"
    assert services.resolve(c1, "C1-D017")["kind"] == "none"
    # Other proceedings keep their own placements.
    assert len(services.placements_for(world["C2"], world["c2_ev42"].versions.get(number=1), 5)) == 1
    client = world["client"]
    assert client.get("/api/proceedings/C1/binder-locations", {"label": "EV-0042", "v": 1, "page": 5}).status_code == 404
    rows = client.get(f"/api/proceedings/C1/binder-editions/{c1_edition(1).id}/index").json()["rows"]
    hidden = next(r for r in rows if r["leaf"] == 143)
    assert hidden["available"] is False and hidden["evidence_label"] is None and "EV-0042" not in str(rows)


# ------------------------------------------------------------------ API


def test_search_locations_match_separate_lookups_with_one_batch_and_revocation(world):
    p, item = world["C1"], world["ev42"]
    v = item.versions.get(number=1)
    other = world["c2_ev42"].versions.get(number=1)
    keys = {(v.pk, n) for n in [None, *range(1, 21)]}
    with CaptureQueriesContext(connection) as queries:
        found = extensions.search_locations(p, keys | {(other.pk, 5)})
    assert len(queries) <= 5
    assert set(found) == keys  # the other proceeding has the same printed evidence number
    labels = [row["label"] for row in services.aliases_for(p, item)]
    for page in (None, 1, 5, 9, 20):
        assert found[v.pk, page] == (labels, services.placements_for(p, v, page))
    assert [(r["edition"], r["leaf"], r["passage"]) for r in found[v.pk, 5][1]] == [
        (1, 143, True), (2, 157, True),
    ]
    assert found[v.pk, 20] == (labels, [])
    UseGrant.objects.filter(proceeding=p, acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    assert not extensions.search_locations(p, keys)


def test_binder_locations_for_reader_header(world):
    resp = world["client"].get("/api/proceedings/C1/binder-locations", {"label": "EV-0042", "v": 1, "page": 5})
    body = resp.json()
    assert [a["label"] for a in body["aliases"]] == ["C1-D017"]
    assert sorted((p["edition"], p["leaf"]) for p in body["placements"]) == [(1, 143), (2, 157)]
    for p in body["placements"]:
        assert {"edition", "binder", "volume", "tab", "leaf", "printed_label", "source_page", "frozen"} <= set(p)
    c3 = world["client"].get("/api/proceedings/C3/binder-locations", {"label": "EV-0042", "v": 1, "page": 5}).json()
    assert c3["placements"] == [] and [a["label"] for a in c3["aliases"]] == ["C3-D026"]


def test_map_printed_binder_by_range_then_freeze_and_print_index(world):
    client = world["client"]
    resp = client.post("/api/proceedings/C2/binders", {"title": "Hearing brief", "hearing": "Chambers"}, format="json")
    assert resp.status_code == 201
    edition_id = resp.json()["editions"][0]["id"]
    base = f"/api/proceedings/C2/binder-editions/{edition_id}"
    assert client.post(f"{base}/leaves", {"volume": 1, "tab": "1", "leaf_start": 1, "kind": "cover"},
                       format="json").status_code == 201
    # "volume 1, tab 1, leaves 2–6 = C2-R009 v1 pages 1–5", printed 101..105
    resp = client.post(f"{base}/leaves", {"volume": 1, "tab": "1", "leaf_start": 2, "leaf_end": 6, "label": "C2-R009",
                                          "version": 1, "page_start": 1, "printed_label": "101"}, format="json")
    assert resp.status_code == 201, resp.content
    leaves = [r for r in resp.json()["leaves"] if r["kind"] == "source"]
    assert [(r["leaf"], r["source_page"], r["printed_label"]) for r in leaves] == [
        (2, 1, "101"), (3, 2, "102"), (4, 3, "103"), (5, 4, "104"), (6, 5, "105")]
    # Overlap is refused.
    resp = client.post(f"{base}/leaves", {"volume": 1, "tab": "1", "leaf_start": 6, "kind": "blank"}, format="json")
    assert resp.status_code == 400
    # A range beyond the source's pages is refused when the page count is known; a bad label is a 404.
    resp = client.post(f"{base}/leaves", {"volume": 1, "tab": "2", "leaf_start": 10, "label": "EV-0901",
                                          "page_start": 1}, format="json")
    assert resp.status_code == 404
    r = client.get("/api/proceedings/C2/binders/resolve", {"q": "Hearing printed 105"}).json()
    assert r["kind"] == "none"  # "Hearing" isn't location syntax
    r = client.get("/api/proceedings/C2/binders/resolve", {"q": "printed 105"}).json()
    assert r["kind"] == "reverse" and r["candidates"][0]["leaf"] == 6 and r["candidates"][0]["frozen"] is False
    resp = client.post(f"{base}/freeze")
    assert resp.status_code == 200 and resp.json()["frozen"] and len(resp.json()["manifest_sha256"]) == 64
    index = client.get(f"{base}/index").json()
    assert index["edition"]["status"] == "frozen"
    row = next(r for r in index["rows"] if r["leaf"] == 6)
    assert (row["evidence_label"], row["alias"], row["source_page"], row["printed_label"]) == (
        "EV-0042", "C2-R009", 5, "105")
    binders = client.get("/api/proceedings/C2/binders").json()
    assert {b["title"] for b in binders} == {"Application record", "Hearing brief"}


def test_empty_edition_cannot_freeze_and_new_edition_numbers_up(world):
    client = world["client"]
    binder = client.post("/api/proceedings/C3/binders", {"title": "Empty"}, format="json").json()
    ed = binder["editions"][0]
    assert ed["number"] == 1 and ed["status"] == "draft"
    assert client.post(f"/api/proceedings/C3/binder-editions/{ed['id']}/freeze").status_code == 400
    resp = client.post(f"/api/proceedings/C3/binders/{binder['id']}/editions", {}, format="json")
    assert resp.json()["number"] == 2
    assert client.post(f"/api/proceedings/C1/binders/{binder['id']}/editions", {}, format="json").status_code == 404


def test_alias_crud(world):
    client = world["client"]
    resp = client.post("/api/proceedings/C2/aliases", {"label": "C2-R010", "evidence_label": "EV-0042",
                                                       "namespace": "R"}, format="json")
    assert resp.status_code == 201
    dup = client.post("/api/proceedings/C2/aliases", {"label": "c2-r010", "evidence_label": "EV-0042"}, format="json")
    assert dup.status_code == 400
    labels = [a["label"] for a in client.get("/api/proceedings/C2/aliases").json()]
    assert labels == ["C2-R009", "C2-R010"]
    assert services.resolve(world["C2"], "C2-R010")["item"]["label"] == "EV-0042"
    assert client.delete(f"/api/proceedings/C1/aliases/{resp.json()['id']}").status_code == 404
    assert client.delete(f"/api/proceedings/C2/aliases/{resp.json()['id']}").status_code == 204


def test_seed_is_idempotent_and_reset_removes_frozen_editions(world):
    assert binders_seed.seed(world["user"])
    assert BinderEdition.objects.filter(binder__proceeding__code="C1").count() == 2
    removed = binders_seed.remove_synthetic()
    assert removed >= 3
    assert not BinderEdition.objects.exists() and not BinderLeaf.objects.exists()
    # The purge opt-in ends with the purge: a re-seeded frozen edition is guarded again.
    binders_seed.seed(world["user"])
    with pytest.raises(DatabaseError), transaction.atomic():
        BinderLeaf.objects.filter(edition=c1_edition(1)).update(source_page=1)


def test_privileged_item_stays_out_of_court_binders_and_exhibits(world):
    """Privilege is the user's own "not for court" tag: private binders may hold the item,
    shareable binders and court exhibits refuse it, and freezing re-checks."""
    from caseorg_core.review import services as review_services

    client, user = world["client"], world["user"]
    shareable = client.post("/api/proceedings/C2/binders", {"title": "Court book", "audience": "shareable"},
                            format="json").json()
    private = client.post("/api/proceedings/C2/binders", {"title": "My notes binder"}, format="json").json()
    court = f"/api/proceedings/C2/binder-editions/{shareable['editions'][0]['id']}"
    mine = f"/api/proceedings/C2/binder-editions/{private['editions'][0]['id']}"
    leaf = {"volume": 1, "tab": "1", "leaf_start": 1, "label": "C2-R009", "version": 1, "page_start": 1}

    # Mapped before it was tagged; tagging afterwards blocks the freeze.
    assert client.post(f"{court}/leaves", leaf, format="json").status_code == 201
    review_services.record_assessment(item=world["c2_ev42"], user=user, state="asserted", grounds=["litigation"])
    resp = client.post(f"{court}/freeze")
    assert resp.status_code == 400 and "privileged" in resp.json()["detail"]

    resp = client.post(f"{court}/leaves", {**leaf, "leaf_start": 2}, format="json")
    assert resp.status_code == 400 and "can't be used in court" in resp.json()["detail"]
    assert client.post(f"{mine}/leaves", leaf, format="json").status_code == 201

    resp = client.post("/api/proceedings/C2/exhibits",
                       {"evidence_label": "EV-0042", "designation": "A", "hearing": "Chambers"}, format="json")
    assert resp.status_code == 400 and "privileged" in resp.json()["detail"]

    # Clearing the tag removes the privilege objection (sharing clearance is a separate check).
    review_services.record_assessment(item=world["c2_ev42"], user=user, state="reviewed_no_privilege")
    resp = client.post(f"{court}/freeze")
    assert resp.status_code == 200 or "privileged" not in resp.json()["detail"]
    assert client.post(f"{court}/leaves", {**leaf, "leaf_start": 2}, format="json").status_code == 201


def test_uncleared_copy_is_flagged_when_added_and_blocks_only_the_freeze(world):
    """A copy not cleared for sharing may be mapped into a court binder; the leaf map flags it
    straight away and the freeze is refused until it is cleared or removed."""
    client = world["client"]
    UseGrant.objects.filter(proceeding=world["C2"], acquisition__evidence_item=world["c2_ev42"]).update(
        audience=UseGrant.Audience.PRIVATE
    )
    shareable = client.post("/api/proceedings/C2/binders", {"title": "Court book", "audience": "shareable"},
                            format="json").json()
    court = f"/api/proceedings/C2/binder-editions/{shareable['editions'][0]['id']}"
    leaf = {"volume": 1, "tab": "1", "leaf_start": 1, "label": "C2-R009", "version": 1, "page_start": 1}

    added = client.post(f"{court}/leaves", leaf, format="json")
    assert added.status_code == 201
    [row] = added.json()["leaves"]
    assert "not cleared for sharing" in row["sharing_problem"]
    resp = client.post(f"{court}/freeze")
    assert resp.status_code == 400 and "not cleared for sharing" in resp.json()["detail"]

    UseGrant.objects.filter(proceeding=world["C2"], acquisition__evidence_item=world["c2_ev42"]).update(
        audience=UseGrant.Audience.SHAREABLE
    )
    assert client.get(court).json()["leaves"][0]["sharing_problem"] is None
    assert client.post(f"{court}/freeze").status_code == 200


# ---------------------------------------------------------- record profiles


def test_record_profiles_paper_vs_pd72_guidance_and_defaults(world):
    client = world["client"]

    # Default binder uses private_prep and private audience.
    default_resp = client.post("/api/proceedings/C2/binders", {"title": "Working notes"}, format="json")
    assert default_resp.status_code == 201
    default_body = default_resp.json()
    assert default_body["record_profile"] == "private_prep"
    assert default_body["record_profile_label"] == "Private preparation binder"
    assert default_body["audience"] == "private"
    assert default_body["profile_guidance"]["audience_default"] == "private"

    # Ordinary paper application record (Rule 8-1(15)): excludes authorities & affidavits of service.
    paper_resp = client.post(
        "/api/proceedings/C2/binders",
        {"title": "Paper Chambers Record", "record_profile": "paper_app_record"},
        format="json",
    )
    assert paper_resp.status_code == 201
    paper = paper_resp.json()
    assert paper["record_profile"] == "paper_app_record"
    assert paper["record_profile_label"] == "Ordinary paper application record (Rule 8-1(15))"
    assert paper["audience"] == "shareable"
    paper_guidance = paper["profile_guidance"]
    assert "Rule 8-1(15)" in paper_guidance["rule_ref"]
    assert any("authorities" in item.lower() for item in paper_guidance["excluded_items"])
    assert any("affidavits of service" in item.lower() for item in paper_guidance["excluded_items"])
    assert not any("authorities" in item.lower() for item in paper_guidance["required_sections"])

    # Electronic application record (PD-72 pilot): requires relied-on authorities in single PDF.
    pd72_resp = client.post(
        "/api/proceedings/C2/binders",
        {"title": "PD-72 Electronic Record", "record_profile": "pd72_electronic"},
        format="json",
    )
    assert pd72_resp.status_code == 201
    pd72 = pd72_resp.json()
    assert pd72["record_profile"] == "pd72_electronic"
    assert pd72["record_profile_label"] == "Electronic application record (PD-72 pilot)"
    assert pd72["audience"] == "shareable"
    pd72_guidance = pd72["profile_guidance"]
    assert "PD-72" in pd72_guidance["rule_ref"]
    assert any(
        "authorities" in item.lower() and "searchable" in item.lower()
        for item in pd72_guidance["required_sections"]
    )
    assert any("30 min" in item.lower() for item in pd72_guidance["excluded_items"])

    # Edition detail and printable index expose the binder's profile and guidance.
    ed_id = pd72["editions"][0]["id"]
    detail = client.get(f"/api/proceedings/C2/binder-editions/{ed_id}").json()
    assert detail["binder"]["record_profile"] == "pd72_electronic"
    assert detail["binder"]["profile_guidance"] == pd72_guidance
    index = client.get(f"/api/proceedings/C2/binder-editions/{ed_id}/index").json()
    assert index["binder"]["record_profile"] == "pd72_electronic"
    assert index["binder"]["record_profile_label"] == "Electronic application record (PD-72 pilot)"
