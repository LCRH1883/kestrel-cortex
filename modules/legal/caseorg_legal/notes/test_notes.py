"""Case notes: many dated notes, linked to any record of the case, in one list."""

from datetime import datetime

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.tests.test_numbers import ingest
from caseorg_core.documents.models import UseGrant
from caseorg_core.drafts import services
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review.models import Restriction
from caseorg_legal.arguments.models import RecordLink
from caseorg_legal.arguments.test_overview import user  # noqa: F401
from caseorg_legal.arguments.tests import anchor, client, procs, source  # noqa: F401

from .places import record_at
from .service import NoteCatalog

URL = "/api/proceedings/C1/notes"
CLAIM, ITEM = "claim:A2", "evidence:EV-8001"
KEY = "note-key-0001"


@pytest.fixture(autouse=True)
def vault(isolated_vault):
    return isolated_vault


def make(client, key=KEY, **body):
    response = client.post(URL, {"idempotency_key": key, **body}, format="json")
    assert response.status_code in (200, 201), response.content
    return response.json()


def listed(client, query=""):
    response = client.get(URL + query)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    return response.json()["notes"]


def keys(row):
    return {link["key"] for link in row["links"]}


def test_a_note_is_made_linked_dated_and_listed_with_its_opening_words(client, source):
    made = make(client, title="Call with the clerk", links=[CLAIM, ITEM, "claim:GONE"],
                content="# Call with the clerk\n\nThe **hearing** moves to <u>Tuesday</u>, see [EV-8001](/c/C1/read/EV-8001).",
                noted_at="2026-03-03T09:30:00-08:00")
    assert made["not_linked"] == ["claim:GONE"]
    [row] = listed(client)
    assert row["title"] == "Call with the clerk"
    assert row["snippet"] == "The hearing moves to Tuesday, see EV-8001."
    assert row["noted_at"].startswith("2026-03-03T")
    assert {link["key"]: link["manual"] for link in row["links"]} == {CLAIM: True, ITEM: True}
    assert row["url"] == f"/c/C1/notes/{made['id']}"
    # Both records show the note among their linked records, at its own address.
    shown = client.get(f"/api/proceedings/C1/record-links?source={CLAIM}").json()["links"]
    assert [(d["group"], d["url"]) for d in shown if d["key"] == f"draft:{made['id']}"] == [("Notes", row["url"])]


def test_the_same_key_never_makes_a_second_note(client, source):
    first = make(client, content="Once", links=[CLAIM])
    again = make(client, content="Once, and more typed since", links=[CLAIM])
    # The reply says it is the note already made, with the text the server holds, so the rest can be saved onto it.
    assert (again["id"], again["replayed"], again["content"]) == (first["id"], True, "Once")
    assert first["replayed"] is False
    assert len(listed(client)) == 1 and RecordLink.objects.count() == 1


def test_links_are_added_and_taken_off_and_the_date_can_change(client, source):
    note = make(client, content="Text")["id"]
    saved = WorkingDocument.objects.get(pk=note).updated_at
    assert keys(client.post(f"{URL}/{note}/links", {"target": CLAIM}, format="json").json()) == {CLAIM}
    assert keys(client.post(f"{URL}/{note}/links", {"target": ITEM}, format="json").json()) == {CLAIM, ITEM}
    assert keys(client.delete(f"{URL}/{note}/links", {"target": CLAIM}, format="json").json()) == {ITEM}
    assert client.post(f"{URL}/{note}/links", {"target": f"draft:{note}"}, format="json").status_code == 400
    assert client.post(f"{URL}/{note}/links", {"target": "case:C1"}, format="json").status_code == 404
    assert client.post(f"{URL}/{note}/links", {"target": "https://example.org"}, format="json").status_code == 404
    dated = client.patch(f"{URL}/{note}", {"noted_at": "2026-01-02T10:00"}, format="json").json()
    # A time without an offset is read in the app's own time zone.
    assert datetime.fromisoformat(dated["noted_at"]) == timezone.make_aware(datetime(2026, 1, 2, 10))
    assert client.patch(f"{URL}/{note}", {"noted_at": None}, format="json").json()["noted_at"] is None
    assert WorkingDocument.objects.get(pk=note).updated_at == saved, "a date is not an edit of the text"


def test_search_reads_the_whole_text_and_archived_notes_are_marked(client):
    make(client, title="Fees", content="word " * 200 + "retainer agreement")
    other = make(client, key="note-key-0002", title="Other", content="Nothing here")["id"]
    assert [n["title"] for n in listed(client, "?q=agreement+RETAINER")] == ["Fees"]
    assert client.post(f"/api/proceedings/C1/drafts/{other}/archive").status_code == 200
    assert {n["title"]: bool(n["archived_at"]) for n in listed(client)} == {"Fees": False, "Other": True}


def test_notes_about_a_record_by_name_or_by_the_screen_it_is_open_on(client, source):
    note = make(client, title="On the item", content="Text", links=[ITEM])["id"]
    for query in (f"source={ITEM}", "path=/c/C1/evidence/EV-8001", "path=/c/C1/read/EV-8001%3Fv%3D1%26page%3D2"):
        body = client.get(f"{URL}/about?{query}").json()
        assert body["record"]["key"] == ITEM, query
        assert [n["id"] for n in body["notes"]] == [note]
    for path in ("/c/C1/evidence", "/c/C2/evidence/EV-8001", "/health", "/c/C1/read/NOPE"):
        assert client.get(f"{URL}/about", {"path": path}).json() == {"record": None, "notes": []}, path
    assert client.get(f"{URL}/about?source=claim:NOPE").status_code == 404


def test_every_screen_with_an_address_names_its_record(client, user, procs, source):  # noqa: F811
    catalog = NoteCatalog(procs["C1"], user)
    mail = ingest(user, fixtures.email_a())
    task = client.post("/api/proceedings/C1/tasks", {"title": "Call"}, format="json").json()["id"]
    for path, kind in ((f"/c/C1/correspondence/{mail.label}", "mail"), ("/c/C1/claims/A2?use=4", "claim"),
                       (f"/c/C1/tasks?id={task}", "task")):
        assert record_at(catalog, path)[0] == kind, path
    for path in ("/c/C1/claims", "/c/C1/tasks", "/c/C1/tasks?id=zz", "/c/C1/chats/timeline", "", "nonsense"):
        assert record_at(catalog, path) is None, path


def test_a_note_can_be_about_a_restricted_item_but_never_one_out_of_the_case(client, user, source):  # noqa: F811
    note = make(client, content="Text", links=[ITEM])["id"]
    Restriction.objects.create(item=source[0], category="private", created_by=user)
    assert keys(listed(client)[0]) == {ITEM}
    assert client.get(f"{URL}/about?source={ITEM}").json()["notes"][0]["id"] == note
    # The shared links between records still hide it, at both ends.
    assert client.get(f"/api/proceedings/C1/record-links?source=draft:{note}").json()["links"] == []
    assert client.get(f"/api/proceedings/C1/record-links?source={ITEM}").status_code == 404
    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert keys(listed(client)[0]) == set()
    assert client.get(f"{URL}/about?source={ITEM}").status_code == 404
    assert client.get(f"{URL}/targets?kind=evidence&q=8001").json()["options"] == []


def test_the_picker_offers_every_kind_but_the_case_and_private_imports(client, source):
    body = client.get(f"{URL}/targets?kind=evidence&q=8001").json()
    assert [o["key"] for o in body["options"]] == [ITEM]
    assert "case" not in body["kinds"] and "review" not in body["kinds"]
    for kind in body["kinds"]:
        assert client.get(f"{URL}/targets?kind={kind}").status_code == 200, kind
    assert client.get(f"{URL}/targets?kind=case").status_code == 404


def test_a_quoted_passage_links_the_note_to_its_source(client, source):
    made = client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor(client)]}, format="json")
    assert made.status_code == 201
    [row] = listed(client)
    assert [(link["key"], link["manual"]) for link in row["links"]] == [(ITEM, False)]


def test_word_drafts_and_other_cases_are_not_in_the_list(client):
    assert client.post("/api/proceedings/C1/drafts", {"title": "Word", "format": "docx"}, format="json").status_code == 201
    note = make(client, content="Mine")["id"]
    assert [n["id"] for n in listed(client)] == [note]
    assert client.get("/api/proceedings/C2/notes").json()["notes"] == []
    assert client.patch(f"/api/proceedings/C2/notes/{note}", {"noted_at": None}, format="json").status_code == 404


def test_the_old_notes_text_becomes_one_note_and_is_kept(client):
    Proceeding.objects.filter(code="C1").update(notes="First line\nSecond *line*\n\n# Not a heading")
    assert client.get(URL).json()["earlier_text"] is True
    note = client.post(f"{URL}/carry-over").json()["id"]
    assert client.post(f"{URL}/carry-over").json() == {"id": None}
    body = client.get(URL).json()
    assert body["earlier_text"] is False and [n["id"] for n in body["notes"]] == [note]
    text = client.get(f"/api/proceedings/C1/drafts/{note}").json()["content"]
    assert text == "First line  \nSecond \\*line\\*\n\n\\# Not a heading\n"
    assert body["notes"][0]["snippet"] == "First line Second *line* # Not a heading"
    assert Proceeding.objects.get(code="C1").notes.startswith("First line")


def test_old_text_keeps_its_signs_indents_and_lines(client):
    Proceeding.objects.filter(code="C1").update(notes="Heading?\n---\n- dash\n  + plus\n1. one\n\n    AT&amp;T")
    note = client.post(f"{URL}/carry-over").json()["id"]
    text = client.get(f"/api/proceedings/C1/drafts/{note}").json()["content"]
    nb = "\u00a0"
    assert text == f"Heading?  \n\\---  \n\\- dash  \n{nb * 2}\\+ plus  \n1\\. one\n\n{nb * 4}AT\\&amp;T\n"


def test_old_text_changed_later_by_an_older_copy_is_carried_over_too(client):
    Proceeding.objects.filter(code="C1").update(notes="First")
    client.post(f"{URL}/carry-over")
    Proceeding.objects.filter(code="C1").update(notes="First, then more")
    assert client.get(URL).json()["earlier_text"] is True
    client.post(f"{URL}/carry-over")
    body = client.get(URL).json()
    assert body["earlier_text"] is False
    assert {n["snippet"] for n in body["notes"]} == {"First", "First, then more"}


def test_the_same_old_text_carried_on_two_computers_is_listed_once(client, user):  # noqa: F811
    Proceeding.objects.filter(code="C1").update(notes="Old text")
    first = client.post(f"{URL}/carry-over").json()["id"]
    # The other computer's copy, as it arrives by sync.
    kept = WorkingDocument.objects.get(pk=first)
    other = services.create_document(proceeding=kept.proceeding, user=user, title=kept.title, content=kept.head.text,
                                     origin=kept.origin, derivation=kept.derivation)
    [shown] = listed(client)
    spare = ({first, other.pk} - {shown["id"]}).pop()
    assert client.get(f"{URL}/{spare}").status_code == 200, "nothing is deleted"
    # Once someone uses the other copy it is a note of its own.
    client.post(f"{URL}/{spare}/links", {"target": CLAIM}, format="json")
    assert [n["id"] for n in listed(client)] == [spare]
    client.patch(f"{URL}/{shown['id']}", {"noted_at": "2026-01-02T10:00"}, format="json")
    assert {n["id"] for n in listed(client)} == {first, other.pk}


def test_searching_never_finds_a_note_by_words_that_are_withheld(client, source):
    client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor(client)]}, format="json")
    [row] = listed(client)
    doc = WorkingDocument.objects.select_related("head").get(pk=row["id"])
    word = max(doc.head.text.split(), key=len)
    assert len(listed(client, "?q=" + word)) == 1
    UseGrant.objects.filter(acquisition=source[2]).update(status=UseGrant.Status.REVOKED)
    assert listed(client)[0]["restricted"] is True
    assert listed(client, "?q=" + word) == []


def test_notes_about_a_record_include_a_colleagues(client, source):
    make(client, title="Mine", content="Text", links=[CLAIM])
    colleague = APIClient()
    colleague.force_authenticate(get_user_model().objects.create_superuser("colleague", password="a-long-test-password"))
    assert [n["title"] for n in colleague.get(f"{URL}/about?source={CLAIM}").json()["notes"]] == ["Mine"]


def test_more_notes_do_not_mean_more_queries(client, source):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            listed(client)
        return len(seen)

    make(client, content="Text", links=[CLAIM, ITEM])
    before = queries()
    for n in range(12):
        make(client, key=f"note-key-1{n:03}", content="Text", links=[CLAIM, ITEM])
    assert queries() == before
