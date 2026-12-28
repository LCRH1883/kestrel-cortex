import hashlib

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant

from .models import Anchor
from .testing import make_source

PASSWORD = "a-long-test-password"
KOREAN = "제목: 승인 요청 😀 상태\n승인 요청은 아직 보류 중입니다. 😀 끝.\nRepeat me. Repeat me."


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


@pytest.fixture
def source(user, c1):
    return make_source(user, c1, "EV-7001", [("Cover page", "embedded"), (KOREAN, "ocr"), ("Last page text", "embedded")])


def post(client, code="C1", **body):
    return client.post(f"/api/proceedings/{code}/anchors", body, format="json")


def test_code_point_offsets_with_hangul_and_emoji(client, source):
    sentence = "승인 요청은 아직 보류 중입니다. 😀 끝."
    start = KOREAN.index(sentence)  # Python indices are code points
    resp = post(client, label="EV-7001", version=1, page=2, start=start, end=start + len(sentence))
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == sentence
    assert body["origin"] == "ocr"
    assert body["segments"][0]["start"] == start
    assert body["prefix"].endswith("😀 상태\n")
    assert body["suffix"].startswith("\nRepeat me.")
    assert Anchor.objects.get(id=body["id"]).quote_sha256 == hashlib.sha256(sentence.encode()).hexdigest()
    # UTF-16 offsets differ once an emoji precedes the selection; the server must not accept them blindly.
    utf16_start = len(KOREAN[:start].encode("utf-16-le")) // 2
    assert utf16_start == start + 1
    wrong = post(client, label="EV-7001", version=1, page=2, start=utf16_start, end=utf16_start + len(sentence))
    assert wrong.status_code == 201 and wrong.json()["quote"] != sentence


def test_repeated_text_resolves_by_offset(client, source):
    first = KOREAN.index("Repeat me.")
    second = KOREAN.index("Repeat me.", first + 1)
    a = post(client, label="EV-7001", version=1, page=2, start=first, end=first + 10).json()
    b = post(client, label="EV-7001", version=1, page=2, start=second, end=second + 10).json()
    assert a["quote"] == b["quote"] == "Repeat me."
    assert a["segments"][0]["start"] != b["segments"][0]["start"]
    ra, rb = a["segments"][0]["rects"][0], b["segments"][0]["rects"][0]
    assert ra[1] == rb[1] and rb[0] > ra[2], "second occurrence is to the right on the same line"
    assert b["prefix"].endswith("Repeat me. ")


def test_reader_reuses_exact_anchor_without_merging_repeated_text_or_changed_runs(client, source, user, c1):
    item, version, _ = source
    run = version.extraction_runs.get()
    first = KOREAN.index("Repeat me.")
    second = KOREAN.index("Repeat me.", first + 1)
    request = {"label": item.label, "version": version.number, "page": 2, "run_id": run.id, "reuse": True}
    selected = post(client, **request, start=first, end=first + 10).json()
    assert post(client, **request, start=first - 1, end=first + 10).json()["id"] == selected["id"]
    other = post(client, **request, start=second, end=second + 10).json()
    assert other["quote"] == selected["quote"] and other["id"] != selected["id"]
    assert other["prefix"] != selected["prefix"]

    make_source(user, c1, item.label, [("New reading", "embedded")])
    assert post(client, **request, start=first, end=first + 10).status_code == 409


def test_rects_one_per_line_and_partial_words_clipped(client, source):
    text = KOREAN
    start = text.index("상태") + 1  # mid-word on line 1
    end = text.index("아직") + 2      # end of a word on line 2
    body = post(client, label="EV-7001", version=1, page=2, start=start, end=end).json()
    rects = body["segments"][0]["rects"]
    assert len(rects) == 2
    assert all(0 <= v <= 1 for r in rects for v in r)
    assert rects[0][1] < rects[1][1]


def test_whitespace_is_trimmed_and_quote_comes_from_server(client, source):
    start = KOREAN.index("Repeat") - 1
    body = post(client, label="EV-7001", version=1, page=2, start=start, end=start + 11, quote="forged").json()
    assert body["quote"] == "Repeat me."


def test_multi_page_segments(client, source):
    resp = post(client, label="EV-7001", version=1, segments=[
        {"page": 1, "start": 6, "end": 10}, {"page": 3, "start": 0, "end": 4},
    ])
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == "page\nLast"
    assert (body["page_start"], body["page_end"]) == (1, 3)
    assert body["origin"] == "embedded"
    mixed = post(client, label="EV-7001", version=1, segments=[
        {"page": 1, "start": 0, "end": 5}, {"page": 2, "start": 0, "end": 2},
    ]).json()
    assert mixed["origin"] == "mixed"


@pytest.mark.parametrize("body", [
    {"page": 2, "start": 0, "end": len(KOREAN) + 1},
    {"page": 2, "start": 5, "end": 5},
    {"page": 9, "start": 0, "end": 3},
    {"segments": [{"page": 3, "start": 0, "end": 2}, {"page": 1, "start": 0, "end": 2}]},
    {"page": 2, "start": 0},
    {"page": 2, "start": 0, "end": 3, "rect": [0, 0, 0.5, 0.5]},
    {"page": 1, "rect": [0.5, 0, 0.4, 0.5], "description": "stamp"},
    {"page": 1, "rect": [0, 0, 0.5, 0.5]},
    {"page": 7, "rect": [0, 0, 0.5, 0.5], "description": "stamp"},
])
def test_out_of_range_or_malformed_rejected(client, source, body):
    resp = post(client, label="EV-7001", version=1, **body)
    assert resp.status_code == 400, resp.content
    assert Anchor.objects.count() == 0


def test_region_anchor(client, source):
    resp = post(client, label="EV-7001", version=1, page=1, rect=[0.1, 0.2, 0.4, 0.3], description="Signature block")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["kind"] == "region" and body["quote"] == "" and body["description"] == "Signature block"
    assert body["segments"][0]["rects"] == [[0.1, 0.2, 0.4, 0.3]]


def test_scope_cross_proceeding(client, source, user):
    start = 0
    created = post(client, label="EV-7001", version=1, page=1, start=start, end=5).json()
    # C2 has no grant: cannot create there, cannot read the C1 anchor there.
    assert post(client, "C2", label="EV-7001", version=1, page=1, start=0, end=5).status_code == 404
    assert client.get(f"/api/proceedings/C2/anchors/{created['id']}").status_code == 404
    assert client.get(f"/api/proceedings/C1/anchors/{created['id']}").json()["quote"] == "Cover"
    assert client.get("/api/proceedings/C1/anchors/999999").status_code == 404
    # Revoking the grant hides it immediately.
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-7001").update(status=UseGrant.Status.REVOKED)
    assert client.get(f"/api/proceedings/C1/anchors/{created['id']}").status_code == 404


def test_text_not_ready_is_409(client, source):
    from caseorg_core.extraction.models import ExtractionRun

    ExtractionRun.objects.update(status=ExtractionRun.Status.RUNNING)
    assert post(client, label="EV-7001", version=1, page=1, start=0, end=5).status_code == 409


def test_requires_sign_in(source):
    assert APIClient().post("/api/proceedings/C1/anchors", {}, format="json").status_code == 403
