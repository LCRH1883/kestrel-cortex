"""A passage in a plain-text transcript is named by printed page and line, and leads back to those lines."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.citations import carry
from caseorg_core.citations.models import Anchor, AnchorCarry
from caseorg_core.citations.services import anchor_locator, locator_label
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from . import places
from . import samples as S
from .models import Transcript
from .test_transcripts import T, client, read, three, upload, user  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db


def cite(client, transcript, span) -> dict:
    resp = client.post(f"{T}/{transcript['id']}/anchor", {"range": span}, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def passage(client, anchor_id, code="C1"):
    return client.get(f"/api/proceedings/{code}/anchors/{anchor_id}")


def note(client, anchor_ids):
    resp = client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": anchor_ids}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def test_a_passage_is_called_by_page_and_line_and_names_its_transcript(client, three):
    made = cite(client, three, "45:4–45:5")
    body = passage(client, made["anchor_id"]).json()
    assert body["locator_label"] == made["cite"] == f"{three['label']} 45:4–45:5"
    assert body["locator"] == {"kind": "transcript", "transcript_id": three["id"], "label": three["label"],
                               "range": "45:4–45:5", "page": 2, "page_end": 2}


def test_a_range_over_two_pages(client, three):
    body = passage(client, cite(client, three, "45:9–46:2")["anchor_id"]).json()
    assert body["locator"]["range"] == "45:9–46:2" and body["page_end"] == 3


def test_notes_and_events_use_page_and_line(client, three):
    made = cite(client, three, "45:4–45:5")
    body = note(client, [made["anchor_id"]])
    assert body["title"] == f"Note from {three['evidence_label']} {made['cite']}"
    assert f"— {three['evidence_label']} v1, {made['cite']}" in body["content"] and "PDF" not in body["content"]
    assert body["links"][0]["page_label"] == made["cite"]
    event = client.post("/api/proceedings/C1/events", {
        "description": "Delivery promised", "precision": "unknown",
        "source": {"anchor_id": made["anchor_id"], "source_text": made["cite"], "wording": made["wording"]},
    }, format="json").json()
    assert event["accounts"][0]["source"]["where"] == made["cite"]


def test_a_note_quotes_the_words_without_the_printed_line_numbers(client, three):
    made = cite(client, three, "45:4–45:5")
    lines = [ln["text"] for ln in Transcript.objects.get().lines.filter(page=45, line__in=(4, 5)).order_by("line").values("text")]
    body = note(client, [made["anchor_id"]])
    assert "\n".join(f"> {ln}" for ln in lines) + "\n\n— " in body["content"]
    saved = Anchor.objects.get(id=made["anchor_id"]).quote
    assert "   5   " in saved  # the saved passage is the file's text, as it is
    assert body["links"][0]["status"] == "source-linked"
    assert body["title"] not in body["content"]  # shown once, above the text


def test_whole_pages_of_a_text_file_are_not_called_pdf_pages(client, three):
    resp = client.post("/api/proceedings/C1/drafts/from-source",
                       {"label": three["evidence_label"], "version": 1, "pages": [2]}, format="json")
    assert resp.status_code == 201, resp.content
    assert "page 2 of the text" in resp.json()["content"] and "PDF" not in resp.json()["content"]


def test_a_passage_with_no_transcript_left_is_still_not_a_pdf_page(client, three):
    made = cite(client, three, "45:4")
    Transcript.objects.all().delete()
    body = passage(client, made["anchor_id"]).json()
    assert body["locator_label"] == "page 2 of the text" and body["locator"]["kind"] == "pdf_page"


def test_another_case_and_a_withdrawn_file_give_nothing(client, three):
    made = cite(client, three, "45:4")
    assert passage(client, made["anchor_id"], code="C2").status_code == 404
    item = EvidenceItem.objects.get(label=three["evidence_label"])
    item.acquisitions.first().grants.update(status="revoked")
    assert not scope.all_visible_versions(Transcript.objects.get().evidence_item.proceeding).filter(
        evidence_item=item).exists()
    resp = passage(client, made["anchor_id"])
    assert resp.status_code == 404 and three["label"] not in resp.content.decode()


def test_many_passages_take_a_fixed_number_of_queries(client, three):
    other = read(client, upload(client, S.long_transcript(5), name="Long.txt"))
    ids = [cite(client, three, "45:4")["anchor_id"], cite(client, three, "45:9–46:2")["anchor_id"],
           *(cite(client, other, f"{p}:1–{p}:3")["anchor_id"] for p in range(1, 6))]

    def names(wanted):
        anchors = list(Anchor.objects.filter(id__in=wanted).select_related("version").order_by("id"))
        with CaptureQueriesContext(connection) as seen:
            places.prime(anchors)
            out = [locator_label(a.version, a, anchor_locator(a)) for a in anchors]
        return out, len(seen)

    one, few = names(ids[:1])
    all_names, many = names(ids)
    assert few == many == 2
    assert all_names[1] == f"{three['label']} 45:9–46:2" and all_names[-1] == f"{other['label']} 5:1–5:3"


def test_a_note_with_many_passages_takes_a_fixed_number_of_queries(client, three):
    ids = [cite(client, three, f"45:{n}")["anchor_id"] for n in (1, 2, 3, 4, 5)]

    def opening(wanted):
        url = f"/api/proceedings/C1/drafts/{note(client, wanted)['id']}"
        with CaptureQueriesContext(connection) as seen:
            links = client.get(url).json()["links"]
        assert all(x["page_label"].startswith(three["label"]) for x in links)
        return len(seen)

    assert opening(ids[:1]) == opening(ids)


def test_a_passage_left_behind_by_a_replaced_file_shows_its_words(client, three):
    anchor = Anchor.objects.select_related("version").get(id=cite(client, three, "45:4–45:5")["anchor_id"])
    row = carry._summary([AnchorCarry(old_anchor=anchor, status=AnchorCarry.Status.NOT_FOUND)])["left"][0]
    assert (row["quote"], row["words"]) == (anchor.quote[:160], places.shown(anchor)[:160]) and row["words"] != row["quote"]
