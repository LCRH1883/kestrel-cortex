"""Exports API: prepare (queued → ready in the worker), list, detail, download, delete.

Uses the synthetic world of ``test_snapshots``. The worker task runs synchronously when the request's
transaction commits (``enqueue`` patched to ``freeze``). Where a test needs exact
bytes it pins the JSON-only fallback.
"""

import json

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.review.models import PrivilegeAssessment

from .models import GraphSnapshot, GraphSnapshotFile
from .services import export_jobs, snapshots
from .test_snapshots import ALWAYS_HIDDEN, MARKERS, PASSWORD, w  # noqa: F401  (fixture)

BASE = "/api/proceedings/{code}/analysis/exports"
GENERIC = {"detail": "No such record in this proceeding."}


@pytest.fixture
def api(w, monkeypatch):  # noqa: F811
    monkeypatch.setattr(export_jobs, "enqueue", export_jobs.freeze)
    client = APIClient()
    assert client.login(username="exporter", password=PASSWORD)
    return client


@pytest.fixture
def json_only(monkeypatch):
    """Pin the renderer to the JSON-only fallback (the renderer is tested on its own)."""
    monkeypatch.setattr(export_jobs, "_render",
                        lambda data, formats=None: [("snapshot.json", "application/json", snapshots.canonical(data))])


def prepare(api, django_capture_on_commit_callbacks, body, code="C1", status=202):
    with django_capture_on_commit_callbacks(execute=True):
        resp = api.post(BASE.format(code=code), body, format="json")
    assert resp.status_code == status, resp.content
    return resp.json()


def detail(api, local_id, code="C1"):
    resp = api.get(f"{BASE.format(code=code)}/{local_id}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def download(api, href, status=200):
    resp = api.get(href)
    assert resp.status_code == status, getattr(resp, "content", b"")[:300]
    return resp


def all_bytes(api, d) -> bytes:
    """Every stored file, decompressed where it is a ZIP or has zlib streams (a PDF)."""
    import io
    import re
    import zipfile
    import zlib

    out = []
    for f in d["files"]:
        body = download(api, f["href"]).content
        out.append(body)
        if f["name"].endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                out += [z.read(n) for n in z.namelist()]
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", body, re.S):
            try:
                out.append(zlib.decompress(m.group(1)))
            except zlib.error:
                pass
    return b"\n".join(out)


# ------------------------------------------------------------------ prepare, list, detail


def test_prepare_private_chronology_ready_with_edition_1(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    s = prepare(api, django_capture_on_commit_callbacks, {
        "kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"},
        "binder_edition_id": w["ed1"].id,
    })
    assert s["local_id"] == "EX1" and s["kind_label"] and s["audience_label"]
    assert s["binder_edition"] == {"id": w["ed1"].id, "label": "Trial record, edition 1"}
    d = detail(api, "EX1")
    assert d["status"] == "ready" and d["status_label"] == "Ready" and d["error"] == ""
    assert d["frozen_at"] and d["manifest_sha256"] and d["files"]
    names = {f["name"] for f in d["files"]}
    assert "snapshot.json" in names
    src = next(x for x in d["data"]["sources"] if x["evidence_label"] == "EV-0042")
    assert src["paper"][0]["leaf"] == "143"
    assert d["request"]["scope"] == {"kind": "claim", "id": "A12"}
    snap = GraphSnapshot.objects.get(local_id="EX1")
    assert snap.data_sha256 == snapshots.sha256(snapshots.canonical(snap.data))
    assert snap.manifest["files"] == sorted(snap.manifest["files"], key=lambda f: f["name"])
    for f in snap.manifest["files"]:
        stored = GraphSnapshotFile.objects.get(snapshot=snap, name=f["name"])
        assert stored.sha256 == f["sha256"] == snapshots.sha256(bytes(stored.content)) and stored.size == f["size"]


def test_old_snapshot_keeps_leaf_143_after_edition_2_export(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    body = {"kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"}}
    prepare(api, django_capture_on_commit_callbacks, {**body, "binder_edition_id": w["ed1"].id})
    prepare(api, django_capture_on_commit_callbacks, {**body, "binder_edition_id": w["ed2"].id})
    first, second = detail(api, "EX1"), detail(api, "EX2")

    def leaf(d):
        return next(x for x in d["data"]["sources"] if x["evidence_label"] == "EV-0042")["paper"][0]["leaf"]

    assert leaf(first) == "143" and leaf(second) == "157"
    # The frozen file says the same as the frozen data.
    href = next(f["href"] for f in first["files"] if f["name"] == "snapshot.json")
    frozen = json.loads(download(api, href).content)
    assert next(x for x in frozen["sources"] if x["evidence_label"] == "EV-0042")["paper"][0]["leaf"] == "143"


def test_c2_export_resolves_leaf_88(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A1"},
        "binder_edition_id": w["c2ed1"].id,
    }, code="C2")
    d = detail(api, "EX1", code="C2")
    papers = [p for s in d["data"]["sources"] for p in s["paper"]]
    assert {p["leaf"] for p in papers} == {"88"}


def test_list_newest_first(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    for kind in ("chronology", "matrix"):
        prepare(api, django_capture_on_commit_callbacks,
                {"kind": kind, "audience": "private", "scope": {"kind": "claim", "id": "A12"}})
    rows = api.get(BASE.format(code="C1")).json()
    assert [r["local_id"] for r in rows] == ["EX2", "EX1"]
    assert "data" not in rows[0]
    assert api.get(BASE.format(code="C2")).json() == []


# ------------------------------------------------------------------ audience


def test_shareable_relationship_files_never_carry_restricted_text(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "relationship", "audience": "shareable", "scope": {"kind": "incident", "id": "INC-1"},
        "binder_edition_id": w["ed1"].id,
    })
    d = detail(api, "EX1")
    assert d["status"] == "ready" and d["omitted_count"] >= 2
    blob = all_bytes(api, d)
    text = json.dumps(d["data"], ensure_ascii=False).encode()
    for marker in MARKERS:
        assert marker.encode() not in blob and marker.encode() not in text, marker
    for word in (b"omitted", b"redacted", b"Omitted", b"Redacted"):
        assert word not in blob
    assert b"omitted_count" not in blob


def test_private_export_keeps_private_text_but_never_sealed(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "relationship", "audience": "private", "scope": {"kind": "incident", "id": "INC-1"},
    })
    d = detail(api, "EX1")
    text = json.dumps(d["data"], ensure_ascii=False)
    assert "ZQX-MEMBER-NOTE" in text
    for marker in ALWAYS_HIDDEN:
        assert marker not in text


def test_shareable_private_only_kinds_are_400(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    for kind in ("key_events", "worksheet"):
        resp = api.post(BASE.format(code="C1"), {"kind": kind, "audience": "shareable", "scope": {"kind": "case"}},
                        format="json")
        assert resp.status_code == 400
    assert not GraphSnapshot.objects.exists()


def test_download_409_when_a_shareable_source_is_no_longer_cleared(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "chronology", "audience": "shareable", "scope": {"kind": "claim", "id": "A12"},
    })
    d = detail(api, "EX1")
    href = d["files"][0]["href"]
    download(api, href)
    from caseorg_core.documents.models import EvidenceItem

    PrivilegeAssessment.objects.create(item=EvidenceItem.objects.get(label="EV-0042"), state="asserted",
                                       reviewer=w["user"], reviewed_at=timezone.now())
    resp = download(api, href, status=409)
    assert resp.json()["detail"] == ("A source in this export is no longer cleared for this audience; "
                                     "prepare a new export.")
    # The frozen data itself is unchanged.
    assert api.get(f"{BASE.format(code='C1')}/EX1").status_code == 409
    assert GraphSnapshot.objects.get(local_id="EX1").data == d["data"]


# ------------------------------------------------------------------ validation and 404s


@pytest.mark.parametrize("body,status", [
    ({"kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A99"}}, 404),
    ({"kind": "chronology", "audience": "private", "scope": {"kind": "incident", "id": "INC-9"}}, 404),
    ({"kind": "proof", "audience": "private", "scope": {"kind": "argument", "id": 987654}}, 404),
    ({"kind": "relationship", "audience": "private", "scope": {"kind": "view", "id": 987654}}, 404),
    ({"kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"},
      "binder_edition_id": 987654}, 404),
    ({"kind": "relationship", "audience": "private", "scope": {"kind": "case"}, "compare": ["ZZ9"]}, 404),
    ({"kind": "nope", "audience": "private", "scope": {"kind": "case"}}, 400),
    ({"kind": "chronology", "audience": "everyone", "scope": {"kind": "case"}}, 400),
    ({"kind": "matrix", "audience": "private", "scope": {"kind": "incident", "id": "INC-1"}}, 400),
    ({"kind": "chronology", "audience": "private", "scope": {"kind": "case"}, "date_from": "2024-04-01",
      "date_to": "2024-03-01"}, 400),
    ({"kind": "chronology", "audience": "private", "scope": {"kind": "case"}, "formats": ["exe"]}, 400),
    ({"kind": "chronology", "audience": "private"}, 400),
])
def test_validation(w, api, django_capture_on_commit_callbacks, body, status):  # noqa: F811
    resp = api.post(BASE.format(code="C1"), body, format="json")
    assert resp.status_code == status, resp.content
    if status == 404:
        assert resp.json() == GENERIC
    assert not GraphSnapshot.objects.exists()


def test_foreign_and_draft_editions(w, api):  # noqa: F811
    base = {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}}
    resp = api.post(BASE.format(code="C1"), {**base, "binder_edition_id": w["c2ed1"].id}, format="json")
    assert resp.status_code == 404 and resp.json() == GENERIC
    resp = api.post(BASE.format(code="C1"), {**base, "binder_edition_id": w["draft"].id}, format="json")
    assert resp.status_code == 400


def test_unknown_ids_and_files_are_generic_404(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    for url in (f"{BASE.format(code='C1')}/EX9", f"{BASE.format(code='C2')}/EX1",
                f"{BASE.format(code='ZZ')}/EX1", f"{BASE.format(code='C1')}/EX1/files/secret.pdf",
                f"{BASE.format(code='C2')}/EX1/files/snapshot.json"):
        resp = api.get(url)
        assert resp.status_code == 404 and resp.json() == GENERIC, url
    assert api.get(BASE.format(code="ZZ")).status_code == 404


def test_download_headers(w, api, django_capture_on_commit_callbacks, json_only):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"}})
    d = detail(api, "EX1")
    assert [f["name"] for f in d["files"]] == ["snapshot.json"]
    resp = download(api, d["files"][0]["href"])
    assert resp["Content-Type"] == "application/json"
    assert resp["Content-Disposition"] == 'attachment; filename="EX1-snapshot.json"'
    assert json.loads(resp.content) == d["data"]
    assert snapshots.sha256(resp.content) == d["files"][0]["sha256"]


def test_delete(w, api, django_capture_on_commit_callbacks):  # noqa: F811
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    assert api.delete(f"{BASE.format(code='C2')}/EX1").status_code == 404
    assert api.delete(f"{BASE.format(code='C1')}/EX1").status_code == 204
    assert not GraphSnapshot.objects.exists() and not GraphSnapshotFile.objects.exists()
    assert api.get(f"{BASE.format(code='C1')}/EX1").status_code == 404
    # A deleted export's id is never handed out again: files carrying "EX1" may already be with someone.
    again = prepare(api, django_capture_on_commit_callbacks,
                    {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    assert again["local_id"] == "EX2"


def test_queued_until_the_worker_runs_and_ready_is_never_rebuilt(w, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    queued = []
    monkeypatch.setattr(export_jobs, "enqueue", queued.append)
    client = APIClient()
    assert client.login(username="exporter", password=PASSWORD)
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post(BASE.format(code="C1"), {"kind": "chronology", "audience": "private",
                                                    "scope": {"kind": "case"}}, format="json")
    assert resp.status_code == 202 and resp.json()["status"] == "queued" and resp.json()["files"] == []
    assert len(queued) == 1
    export_jobs.freeze(queued[0])
    snap = GraphSnapshot.objects.get(id=queued[0])
    assert snap.status == "ready"
    before = (snap.data_sha256, snap.manifest_sha256, snap.frozen_at)
    w["e2"].description = "Edited later"
    w["e2"].save()
    export_jobs.freeze(queued[0])  # a repeated task never touches a ready snapshot
    snap.refresh_from_db()
    assert (snap.data_sha256, snap.manifest_sha256, snap.frozen_at) == before


def test_failure_is_plain(w, api, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    def boom(data, formats=None):
        raise RuntimeError("internal detail /secret/path")

    monkeypatch.setattr(export_jobs, "_render", boom)
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    d = detail(api, "EX1")
    assert d["status"] == "failed" and "secret" not in d["error"] and d["error"]
    assert d["files"] == [] and d["data"] is None


def test_scope_removed_before_the_worker_runs_fails_plainly(w, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    queued = []
    monkeypatch.setattr(export_jobs, "enqueue", queued.append)
    snap = export_jobs.create(w["c1"], w["user"], {"kind": "chronology", "audience": "private",
                                                   "scope": {"kind": "incident", "id": "INC-1"}})
    w["inc"].memberships.all().delete()
    w["inc"].delete()
    export_jobs.freeze(snap.id)
    snap.refresh_from_db()
    assert snap.status == "failed" and snap.error == snapshots.NOT_FOUND


def test_formats_select_files(w, api, django_capture_on_commit_callbacks, monkeypatch):  # noqa: F811
    monkeypatch.setattr(export_jobs, "_render", lambda data, formats=None: [
        ("chronology.pdf", "application/pdf", b"%PDF-1.4 x"), ("chronology.html", "text/html", b"<p>x</p>"),
        ("snapshot.json", "application/json", snapshots.canonical(data)), ("export.zip", "application/zip", b"PK"),
    ])
    prepare(api, django_capture_on_commit_callbacks, {"kind": "chronology", "audience": "private",
                                                      "scope": {"kind": "case"}, "formats": ["pdf", "json"]})
    assert [f["name"] for f in detail(api, "EX1")["files"]] == ["chronology.pdf", "snapshot.json"]


def test_request_formats_are_those_the_kind_produces(w, api, django_capture_on_commit_callbacks, json_only):  # noqa: F811
    # Nothing chosen: every format this kind produces. A chronology has no SVG; a relationship export has.
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    assert detail(api, "EX1")["request"]["formats"] == ["pdf", "html", "json", "zip"]
    prepare(api, django_capture_on_commit_callbacks,
            {"kind": "relationship", "audience": "private", "scope": {"kind": "incident", "id": "INC-1"}})
    assert detail(api, "EX2")["request"]["formats"] == ["pdf", "html", "svg", "json", "zip"]
    # All five asked for a chronology: SVG is dropped from the stored request.
    prepare(api, django_capture_on_commit_callbacks, {"kind": "chronology", "audience": "private",
                                                      "scope": {"kind": "case"},
                                                      "formats": ["svg", "zip", "pdf", "html", "json"]})
    assert detail(api, "EX3")["request"]["formats"] == ["pdf", "html", "json", "zip"]
    prepare(api, django_capture_on_commit_callbacks, {"kind": "chronology", "audience": "private",
                                                      "scope": {"kind": "case"}, "formats": ["svg", "pdf"]})
    assert detail(api, "EX4")["request"]["formats"] == ["pdf"]
    # Only formats this kind never produces: refused, naming the ones it does.
    resp = api.post(BASE.format(code="C1"), {"kind": "chronology", "audience": "private", "scope": {"kind": "case"},
                                             "formats": ["svg"]}, format="json")
    assert resp.status_code == 400 and "PDF, HTML, JSON, ZIP" in resp.json()["detail"]
    assert GraphSnapshot.objects.count() == 4


def test_revoked_exact_use_blocks_frozen_private_export(w, api, django_capture_on_commit_callbacks, json_only):
    from caseorg_core.documents.models import Acquisition, UseGrant
    from caseorg_legal.arguments.models import EvidenceUse

    use = EvidenceUse.objects.get(proceeding=w["c1"], proposition__local_id="P1")
    copy = Acquisition.objects.create(
        evidence_item=use.evidence_item, blob=w["v42"].blob, original_filename="second-copy.pdf",
        request_id="second-copy", created_by=w["user"],
    )
    UseGrant.objects.create(acquisition=copy, proceeding=w["c1"], status=UseGrant.Status.APPROVED)
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "matrix", "audience": "private", "scope": {"kind": "claim", "id": "A12"},
    })
    href = detail(api, "EX1")["files"][0]["href"]
    download(api, href)
    UseGrant.objects.filter(acquisition=use.acquisition, proceeding=w["c1"]).update(status=UseGrant.Status.REVOKED)

    for _ in range(2):
        assert api.get(f"{BASE.format(code='C1')}/EX1").status_code == 409
        assert api.get(BASE.format(code="C1")).json() == []
        download(api, href, status=409)


def test_worker_withholds_files_when_source_is_revoked_during_render(
    w, api, monkeypatch, django_capture_on_commit_callbacks,
):
    from caseorg_core.documents.models import UseGrant

    def revoke_during_render(data, formats=None):
        assert any(source["evidence_label"] == "EV-0042" for source in data["sources"])
        UseGrant.objects.filter(
            proceeding=w["c1"], acquisition__evidence_item=w["v42"].evidence_item,
        ).update(status=UseGrant.Status.REVOKED)
        return [("snapshot.json", "application/json", snapshots.canonical(data))]

    monkeypatch.setattr(export_jobs, "_render", revoke_during_render)
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"},
    })
    snap = GraphSnapshot.objects.get(local_id="EX1")
    assert snap.status == GraphSnapshot.Status.FAILED
    assert snap.data is None and not snap.files.exists()


def test_frozen_shareable_matrix_rechecks_position_pleading(w, api, django_capture_on_commit_callbacks, json_only):
    from .models import FactualProposition, PropositionPosition
    from .test_snapshots import _paragraph_source

    PropositionPosition.objects.create(
        proposition=FactualProposition.objects.get(proceeding=w["c1"], local_id="P1"),
        party=w["a12"].advanced_by, paragraph=_paragraph_source(w), stance="admit", created_by=w["user"],
    )
    prepare(api, django_capture_on_commit_callbacks, {
        "kind": "matrix", "audience": "shareable", "scope": {"kind": "claim", "id": "A12"},
    })
    frozen = detail(api, "EX1")
    assert "Pat Lee" in json.dumps(frozen["data"])
    assert all(source["evidence_label"] == "EV-0042" for source in frozen["data"]["sources"])
    PrivilegeAssessment.objects.create(
        item=w["a43"].version.evidence_item, state="asserted", reviewer=w["user"], reviewed_at=timezone.now(),
    )
    assert api.get(f"{BASE.format(code='C1')}/EX1").status_code == 409
    download(api, frozen["files"][0]["href"], status=409)
    assert GraphSnapshot.objects.get(local_id="EX1").data == frozen["data"]


def test_unverifiable_export_does_not_displace_visible_export(
    api, json_only, django_capture_on_commit_callbacks, monkeypatch,
):
    from . import api_exports

    body = {"kind": "matrix", "audience": "private", "scope": {"kind": "claim", "id": "A12"}}
    for _ in range(2):
        prepare(api, django_capture_on_commit_callbacks, body)
    url = BASE.format(code="C1")
    monkeypatch.setattr(api_exports, "LIST_LIMIT", 1)
    assert [s["local_id"] for s in api.get(url).json()] == ["EX2"]
    latest = GraphSnapshot.objects.filter(local_id="EX2")
    for data in ({}, {"revisions": {"records": [None]}}):
        latest.update(data=data, data_sha256=snapshots.sha256(snapshots.canonical(data)))
        assert api.get(f"{url}/EX2").status_code == 409
        assert [s["local_id"] for s in api.get(url).json()] == ["EX1"]
