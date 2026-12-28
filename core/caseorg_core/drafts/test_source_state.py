"""Is a linked passage still quoted as it was? What the Sources panel and search say. Synthetic data only."""

import uuid

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, UseGrant
from caseorg_core.drafts.testing import client_for, make_text_source, setup_proceedings
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

PAGE = (
    "Minutes of the balustrade meeting.\n"
    "The contractor asked for payment on Friday.\n"
    "The owner did not agree to the extra cost of the railing.\n"
    "The next meeting is on 12 March 2024."
)


@pytest.fixture
def user(db, monkeypatch, isolated_vault):
    return setup_proceedings(monkeypatch)


@pytest.fixture
def client(user):
    return client_for(user)


def source(user, label, *pages, code="C1", origin="embedded"):
    return make_text_source(user, Proceeding.objects.get(code=code), label, list(pages), origin=origin)


def note(client, label, page=1, code="C1", fmt="markdown"):
    resp = client.post(f"/api/proceedings/{code}/drafts/from-source",
                       {"sources": [{"label": label, "version": 1, "pages": [page]}], "format": fmt,
                        "title": "Zephyr note"}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def save(client, doc, content, code="C1"):
    resp = client.put(f"/api/proceedings/{code}/drafts/{doc['id']}/content",
                      {"content": content, "parent_revision": doc["head_revision"],
                       "idempotency_key": uuid.uuid4().hex}, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def hit(client, doc, code="C1"):
    rows = client.get(f"/api/proceedings/{code}/search", {"q": "zephyr"}).json()["results"]
    return next(r for r in rows if r["kind"] == "draft" and r["id"] == doc["id"])


def new_version(user, version, *pages, granted=True):
    """The file replaced by a newer one, with its own reading."""
    item = version.evidence_item
    digest = uuid.uuid4().hex * 2
    blob = Blob.objects.create(proceeding=item.proceeding, sha256=digest, size=1, media_type="application/pdf",
                               relative_path=f"t/{digest}")
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename="new.pdf",
                                     request_id=uuid.uuid4().hex, created_by=user)
    if granted:
        UseGrant.objects.create(acquisition=acq, proceeding=item.proceeding, status=UseGrant.Status.APPROVED)
    newer = DocumentVersion.objects.create(evidence_item=item, number=version.number + 1, blob=blob, parent=version,
                                           original_name="new.pdf", kind=version.kind, created_by=user)
    read(newer, *pages)
    return newer


def read(version, *pages, origin="embedded"):
    """One more reading of a version's text."""
    run = ExtractionRun.objects.create(version=version, generation=version.extraction_runs.count() + 1, profile="test",
                                       status=ExtractionRun.Status.READY, page_count=len(pages))
    for i, text in enumerate(pages, start=1):
        SourceBlock.objects.create(run=run, order=i, page=i, origin=origin, text=text,
                                   search_text=normalize_for_search(text), words=[])
    return run


@pytest.mark.parametrize("fmt", ["markdown"])
def test_a_quotation_deleted_on_purpose_is_not_edited(client, user, fmt):
    source(user, "EV-0801", PAGE)
    doc = note(client, "EV-0801", fmt=fmt)
    saved = save(client, doc, "# Zephyr note\n\nMy own thoughts about the railing.\n")
    assert saved["links"][0]["status"] != "source-linked, edited"
    found = hit(client, doc)
    assert found["edited_count"] == 0 and found["source_state"] != "source-linked, edited"


def test_one_sentence_kept_of_a_whole_page_is_still_word_for_word(client, user):
    source(user, "EV-0802", PAGE)
    doc = note(client, "EV-0802")
    saved = save(client, doc, "# Zephyr note\n\n> The owner did not agree to the extra cost of the railing.\n\n"
                              "— EV-0802 v1, PDF p. 1\n")
    assert saved["links"][0]["status"] == "source-linked"
    assert hit(client, doc)["source_state"] == "source-linked"


def test_curly_marks_and_long_dashes_are_not_changes(client, user):
    source(user, "EV-0803", 'The owner\'s letter said "no extra cost" - and nothing else about the railing.')
    doc = note(client, "EV-0803")
    saved = save(client, doc, "# Zephyr note\n\n> The owner’s letter said “no extra cost” — and nothing else about "
                              "the railing.\n")
    assert saved["links"][0]["status"] == "source-linked"


def test_a_number_inside_a_longer_number_is_a_change(client, user):
    source(user, "EV-0804", "The owner paid 100")
    doc = note(client, "EV-0804")
    saved = save(client, doc, "# Zephyr note\n\n> The owner paid 1000\n")
    assert saved["links"][0]["status"] == "source-linked, edited"
    assert hit(client, doc)["edited_count"] == 1


def test_a_newer_version_of_the_source_is_noticed(client, user):
    version = source(user, "EV-0805", PAGE)
    doc = note(client, "EV-0805")
    assert not doc["links"][0].get("newer_version")
    new_version(user, version, PAGE)
    [link] = client.get(f"/api/proceedings/C1/drafts/{doc['id']}").json()["links"]
    assert link["status"] == "source-linked" and link["version"] == 1
    assert link.get("newer_version") == 2


def test_a_newer_version_not_allowed_here_gives_no_hint(client, user):
    version = source(user, "EV-0806", PAGE)
    doc = note(client, "EV-0806")
    new_version(user, version, PAGE, granted=False)
    [link] = client.get(f"/api/proceedings/C1/drafts/{doc['id']}").json()["links"]
    assert not link.get("newer_version")
