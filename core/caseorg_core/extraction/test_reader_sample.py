"""A preview is an excerpt of the same scoped reading as the full reader."""

from types import SimpleNamespace

from rest_framework.test import APIClient

from caseorg_core.documents.models import UseGrant

from . import api, fixtures
from .tests import base, client, ingest, process, user  # noqa: F401 (fixtures)


def test_markdown_excerpt_bounded_and_without_original(client, user):
    source = "# Preview\n\n" + "x" * 1200 + "\n\n" + "\n\n".join(f"Line {i}" for i in range(20))
    version = ingest(user, source.encode(), "report.md")
    url = f"{base(version)}/reader"
    assert client.get(url, {"sample": 1}).json()["sample"] == []
    process(version)
    response = client.get(url, {"sample": 1})
    assert "no-store" in response["Cache-Control"]
    body = response.json()
    assert body["truncated"] and not body["earlier"]
    assert len(body["sample"]) == 12
    assert body["sample"][0] == {"type": "heading", "text": "Preview"}
    assert body["sample"][1]["text"] == "x" * 1024 + "…"
    assert "source" not in body and "blocks" not in body
    assert client.get(url).json()["source"]["text"] == source


def test_spreadsheet_preview_preserves_cell_boundaries_and_limits(client, user):
    source = 'Name,Notes,Value,D,E,F,G,H,I\n😀,"a\tb",12.50,' + "x" * 140 + ',e,f,g,h,excluded\n'
    version = ingest(user, source.encode("utf-8-sig"), "sample.csv")
    process(version)
    body = client.get(f"{base(version)}/reader?sample=1").json()
    assert body["truncated"]
    assert body["sample"][1]["cells"] == ["😀", "a\tb", "12.50", "x" * 128 + "…", "e", "f", "g", "h"]


def test_preview_omits_hidden_spreadsheet_data(client, user):
    version = ingest(user, fixtures.statement_xlsx(), "sample.xlsx")
    process(version)
    body = client.get(f"{base(version)}/reader?sample=1").json()
    assert len(body["sample"]) == 3
    assert "Excluded" not in str(body)
    assert "cell_notes" not in str(body)
    reader = client.get(f"{base(version)}/reader").json()
    assert reader["blocks"][2]["cell_notes"] == {"D": {"cache_state": "missing", "cached": ""}}
    assert "Excluded" not in str(reader)


def test_sparse_grid_hints_are_bounded_and_separate_from_the_quote():
    hints = api._grid_details({"cells": [[0, 4]], "attributes": {
        "A": {"type": "f", "cache_state": "unverified", "cached": "0" * 500, "merged": "A1:B2"},
        "C": {"type": "e"}, "D": {"type": "n", "raw": "07", "format": "00"},
    }})
    assert hints["cells"] == [[0, 4]]
    assert hints["cell_notes"] == {
        "A": {"cache_state": "unverified", "cached": "0" * 128 + "…", "merged": "A1:B2"},
        "C": {"error": True},
    }


def test_preview_obeys_scope_and_policy(client, user, monkeypatch):
    version = ingest(user, fixtures.hostile_html(), "sample.html")
    process(version)
    url = f"{base(version)}/reader?sample=1"
    body = client.get(url).json()
    assert "Owners' bulletin" in str(body["sample"]) and "<script" not in str(body)
    assert APIClient().get(url).status_code == 403
    assert client.get(url.replace("/C1/", "/C2/")).status_code == 404
    with monkeypatch.context() as denied:
        denied.setattr(api.policy, "decide", lambda *args, **kwargs: SimpleNamespace(allowed=False))
        assert client.get(url).status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item).update(status="revoked")
    assert client.get(url).status_code == 404
