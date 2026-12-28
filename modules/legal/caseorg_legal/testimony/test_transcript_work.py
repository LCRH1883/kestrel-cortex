"""How many excerpts each transcript has, and the claims linked to its lines."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import Restriction
from caseorg_core.transcripts import samples as S
from caseorg_core.transcripts.models import Transcript
from caseorg_core.transcripts.test_transcripts import T, client, read, upload, user  # noqa: F401  (fixtures)

from .models import Excerpt, ExcerptIssue
from .test_testimony import add, csv_file, tr, url  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
COUNTS = "/api/proceedings/C1/testimony/counts"
USES = "/api/proceedings/C1/evidence-uses"


def seal(transcript, user):
    item = EvidenceItem.objects.get(label=transcript["evidence_label"])
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)


def links(client, transcript, code="C1"):
    return client.get(f"/api/proceedings/{code}/testimony/{transcript['id']}/links")


def cite(client, transcript, span) -> int:
    resp = client.post(f"{T}/{transcript['id']}/anchor", {"range": span}, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()["anchor_id"]


def link(client, transcript, span, claim="TZ1", direction="supports"):
    return client.post(USES, {"claim": claim, "anchor_id": cite(client, transcript, span), "direction": direction},
                       format="json")


# --------------------------------------------------------------------------- counts


def test_counts_split_ours_and_theirs(client, tr):
    assert client.get(COUNTS).json() == {}
    add(client, tr, "44:3")
    add(client, tr, "45:3–45:5")
    body = "from_page,from_line,to_page,to_line,memo,issues\n45,7,45,9,theirs,\n"
    client.post(url(tr, "/import"), {"file": csv_file(body)}, format="multipart")
    assert client.get(COUNTS).json() == {str(tr["id"]): {"ours": 2, "theirs": 1}}


def test_another_cases_excerpts_are_not_counted(client, tr):
    add(client, tr, "44:3")
    other = Excerpt.objects.get()
    Excerpt.objects.create(
        proceeding=Proceeding.objects.get(code="C2"), transcript=other.transcript, from_page=45, from_line=1,
        to_page=45, to_line=2, side="ours", created_by=other.created_by)
    assert client.get(COUNTS).json() == {str(tr["id"]): {"ours": 1, "theirs": 0}}
    assert client.get("/api/proceedings/C2/testimony/counts").json() == {}


def test_a_hidden_transcript_gives_no_count(client, tr, user):
    add(client, tr, "44:3")
    seal(tr, user)
    assert client.get(COUNTS).json() == {}


def test_counts_need_a_signed_in_person(tr):
    from rest_framework.test import APIClient

    assert APIClient().get(COUNTS).status_code in (401, 403)


def test_counts_take_the_same_queries_for_one_transcript_and_for_four(client, tr):
    add(client, tr, "44:3")

    def queries():
        with CaptureQueriesContext(connection) as seen:
            found = client.get(COUNTS).json()
        return len(found), len(seen)

    one, few = queries()
    for n in range(3):
        add(client, read(client, upload(client, S.THREE_PAGES + f"\n{n}", name=f"day {n}.txt")), "44:3")
    four, many = queries()
    assert (one, four) == (1, 4) and few == many


# --------------------------------------------------------------------------- links to claims


def test_a_link_on_lines_is_listed_with_its_place_and_words(client, tr):
    assert links(client, tr).json() == []
    made = link(client, tr, "45:4–45:5")
    assert made.status_code == 201, made.content
    link(client, tr, "44:4", claim="TZ2", direction="context")
    first, second = links(client, tr).json()
    assert (first["target"], first["title"], first["direction"], first["range"]) == (
        "TZ2", "Loss (test)", "context", "44:4")
    assert second == {
        "use_id": made.json()["id"], "claim": "TZ1", "target": "TZ1", "title": "Late delivery (test)",
        "direction": "supports", "direction_label": "Supports", "from": [45, 4], "to": [45, 5], "range": "45:4–45:5",
        "quote": "A.  I said they would be delivered within the week. That was my understanding at the time, and I "
                 "had no reason to doubt it.",
        "words": "A.  I said they would be delivered within the week. That was my understanding at the time, and I "
                 "had no reason to doubt it.",
    }
    assert "\n" in made.json()["quote"]  # the saved words stay as the file has them


def test_linking_the_same_lines_twice_keeps_one_link(client, tr):
    assert link(client, tr, "45:4").status_code == 201
    assert link(client, tr, "45:4").status_code == 409
    assert len(links(client, tr).json()) == 1


def test_a_link_and_an_excerpts_claims_stay_apart(client, tr):
    add(client, tr, "45:4", issues=["TZ2"])
    link(client, tr, "45:4")
    assert [r["target"] for r in links(client, tr).json()] == ["TZ1"]
    assert [i.claim.local_id for i in ExcerptIssue.objects.select_related("claim")] == ["TZ2"]
    assert Excerpt.objects.count() == 1


def test_links_made_on_another_reading_are_left_out(client, tr):
    link(client, tr, "45:4")
    again = read(client, tr["evidence_label"])
    assert Transcript.objects.get(id=again["id"]).run_id != Transcript.objects.get(id=tr["id"]).run_id
    assert links(client, again).json() == []
    assert len(links(client, tr).json()) == 1


def test_a_hidden_transcript_or_another_case_gives_no_links(client, tr, user):
    link(client, tr, "45:4")
    assert links(client, tr, code="C2").status_code == 404
    seal(tr, user)
    assert links(client, tr).status_code == 404


def test_links_take_the_same_queries_for_one_and_for_four(client, tr):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            found = links(client, tr).json()
        return len(found), len(seen)

    link(client, tr, "45:4")
    one, few = queries()
    for span in ("44:3", "45:6–46:2", "46:3"):
        link(client, tr, span)
    four, many = queries()
    assert (one, four) == (1, 4) and few == many


def test_a_note_from_lines_quotes_them(client, tr):
    anchor = cite(client, tr, "45:4–45:5")
    body = client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor], "format": "markdown"},
                       format="json").json()
    assert f"{tr['label']} 45:4–45:5" in body["title"]
    assert "I said they would be delivered within the" in body["content"]
