"""A search hit in a plain-text transcript names its page and line, and opens there."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from . import samples as S
from .test_transcripts import client, read, three, upload, user  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db


def found(client, q, **extra):
    resp = client.get("/api/proceedings/C1/search", {"q": q, "kinds": "evidence_passage", **extra})
    assert resp.status_code == 200, resp.content
    return [r for r in resp.json()["results"] if r["kind"] == "evidence_passage"]


@pytest.mark.parametrize("q, mode, first", [
    ('"delivered within the"', "literal", "45:4"),
    ('"The booking confirmation, Exhibit 2"', "literal", "46:1"),
    ("dispatcher", "text", "44:6"),
])
def test_a_hit_opens_at_its_line(client, three, q, mode, first):
    hit = next(r for r in found(client, q, mode=mode) if r["label"] == three["evidence_label"])
    where = hit["locator"]["label"]
    assert hit["locator"]["kind"] == "transcript" and hit["locator"]["transcript_id"] == three["id"]
    assert where.startswith(f"{three['label']} {first}")
    assert hit["url"].startswith(f"/c/C1/transcripts?t={three['id']}&at={first}")


def test_the_same_queries_for_one_hit_and_for_four(client, three):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            rows = [r for r in found(client, "dispatcher", mode="text") if r["locator"]["kind"] == "transcript"]
        return len(rows), len([q for q in seen if "transcripts_transcript" in q["sql"]])

    one, few = queries()
    for n in range(3):
        read(client, upload(client, S.THREE_PAGES + f"\n{n}", name=f"day {n}.txt"))
    four, many = queries()
    assert (one, four) == (1, 4) and few == many == 2
