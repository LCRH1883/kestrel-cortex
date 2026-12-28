"""The chronology names a transcript passage by page and line without asking again for every row."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations.models import Anchor
from caseorg_core.transcripts.test_places import cite
from caseorg_core.transcripts.test_transcripts import client, three, user  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db


def _event(client, made):  # noqa: F811
    resp = client.post("/api/proceedings/C1/events", {
        "description": f"Said at {made['cite']}", "precision": "unknown",
        "source": {"anchor_id": made["anchor_id"], "source_text": made["cite"], "wording": made["wording"]},
    }, format="json")
    assert resp.status_code == 201, resp.content


def _timeline(client):  # noqa: F811
    with CaptureQueriesContext(connection) as queries:
        body = client.get("/api/proceedings/C1/chronology").json()
    sources = [e["accounts"][0]["source"] for e in body["events"] if e["accounts"]]
    assert all(s["words"] and s["quote"] == Anchor.objects.get(id=s["anchor_id"]).quote for s in sources)
    return [s["where"] for s in sources], len(queries)


def test_many_transcript_passages_take_a_fixed_number_of_queries(client, three):  # noqa: F811
    spans = ["45:4", "45:5", "45:9–46:2", "46:1", "46:2"]
    made = [cite(client, three, span) for span in spans]
    _event(client, made[0])
    _timeline(client)  # warm any one-time look-up
    first, few = _timeline(client)
    for one in made[1:]:
        _event(client, one)
    shown, many = _timeline(client)
    assert first == [made[0]["cite"]] and sorted(shown) == sorted(m["cite"] for m in made)
    assert many == few
