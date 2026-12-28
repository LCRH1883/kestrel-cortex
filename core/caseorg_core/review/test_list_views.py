"""Evidence › Files view tabs: Not read, Part-read, No date yet and one per upload, with counts.

Every filter and count starts from documents.scope and the privilege side from review.policy, so an item from
another case, or a privileged item outside the chosen side, never shows in a list or a count.
"""

import datetime
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents import fixtures
from caseorg_core.review import reading, services
from caseorg_core.review.models import ImportBatch, InboxEntry, PrivilegeAssessment

PAGES = [(f"Synthetic page {n}.", "text") for n in range(1, 5)]  # four pages


def _batch(user, key, when):
    batch = ImportBatch.objects.create(request_id=key, initiated_by=user, is_synthetic=True)
    ImportBatch.objects.filter(pk=batch.pk).update(created_at=when)
    batch.refresh_from_db()
    return batch


def _in_batch(acquisition, batch):
    InboxEntry.objects.create(acquisition=acquisition, batch=batch, intake_status=InboxEntry.Status.CLASSIFIED)


@pytest.fixture
def case(db, client):
    """EV-LV-1 part-read, EV-LV-2 fully read, EV-LV-3 unread but dated, EV-LV-4 privileged, unread and undated,
    EV-LV-5 only in the other case. Older upload: 1 and 2. Newer upload: 3 and 4. Other-case upload: 5."""
    user = get_user_model().objects.create_user("lister", password="pw")
    client.force_login(user)
    here = Proceeding.objects.create(code="LVA", title="A", is_synthetic=True)
    other = Proceeding.objects.create(code="LVB", title="B", is_synthetic=True)
    older = _batch(user, "lv-older-batch", datetime.datetime(2026, 11, 1, 9, tzinfo=datetime.UTC))
    newer = _batch(user, "lv-newer-batch", datetime.datetime(2026, 12, 1, 9, tzinfo=datetime.UTC))
    elsewhere = _batch(user, "lv-elsewhere-batch", datetime.datetime(2026, 12, 2, 9, tzinfo=datetime.UTC))
    made = {}
    for n, (proceeding, batch) in enumerate(
        [(here, older), (here, older), (here, newer), (here, newer), (other, elsewhere)], start=1
    ):
        item, version, acquisition = make_source(user, proceeding, f"EV-LV-{n}", PAGES)
        _in_batch(acquisition, batch)
        made[n] = (item, version)
    reading.record(user, made[1][1], [1, 2])
    reading.record(user, made[2][1], [1, 2, 3, 4])
    reading.record(user, made[5][1], [1, 2])  # read in the other case: never counted here
    item3 = made[3][0]
    item3.document_date = datetime.date(2025, 3, 4)
    item3.save(update_fields=["document_date"])
    services.record_assessment(item=made[4][0], user=user, state=PrivilegeAssessment.State.ASSERTED, proceeding=here)
    return {"client": client, "user": user, "here": here, "older": older, "newer": newer, "elsewhere": elsewhere}


def _labels(client, query=""):
    res = client.get(f"/api/proceedings/LVA/evidence{query}")
    assert res.status_code == 200, res.content
    return [row["label"] for row in res.json()]


def _counts(client, view="court"):
    res = client.get(f"/api/proceedings/LVA/evidence-view-counts?view={view}")
    assert res.status_code == 200, res.content
    return res.json()


# --------------------------------------------------------------------------- list filters


def test_not_reviewed_lists_items_with_no_pages_seen(case):
    client = case["client"]
    assert _labels(client, "?reading=unreviewed") == ["EV-LV-3", "EV-LV-4"]
    assert _labels(client, "?reading=unreviewed&view=court") == ["EV-LV-3"]


def test_part_read_lists_items_started_but_not_finished(case):
    assert _labels(case["client"], "?reading=part_read") == ["EV-LV-1"]


def test_no_date_yet_lists_items_without_a_document_date(case):
    client = case["client"]
    assert _labels(client, "?undated=1") == ["EV-LV-1", "EV-LV-2", "EV-LV-4"]
    assert _labels(client, "?undated=1&view=court") == ["EV-LV-1", "EV-LV-2"]


def test_upload_lists_the_files_that_came_in_together(case):
    client, newer = case["client"], case["newer"]
    assert _labels(client, f"?upload={newer.id}") == ["EV-LV-3", "EV-LV-4"]
    assert _labels(client, f"?upload={newer.id}&view=privileged") == ["EV-LV-4"]
    rows = {r["label"]: r for r in client.get("/api/proceedings/LVA/evidence").json()}
    assert rows["EV-LV-3"]["upload"]["id"] == newer.id
    assert rows["EV-LV-1"]["upload"]["id"] == case["older"].id


def test_an_upload_from_another_case_shows_nothing_here(case):
    assert _labels(case["client"], f"?upload={case['elsewhere'].id}") == []


def test_privilege_view_matches_the_old_tabs(case):
    client = case["client"]
    assert _labels(client) == ["EV-LV-1", "EV-LV-2", "EV-LV-3", "EV-LV-4"]  # no view: unchanged list
    assert _labels(client, "?view=all") == ["EV-LV-1", "EV-LV-2", "EV-LV-3", "EV-LV-4"]
    assert _labels(client, "?view=court") == ["EV-LV-1", "EV-LV-2", "EV-LV-3"]
    assert _labels(client, "?view=privileged") == ["EV-LV-4"]


@pytest.mark.parametrize("query", ["?reading=done", "?undated=maybe", "?upload=x", "?view=secret"])
def test_unknown_filter_values_are_refused(case, query):
    assert case["client"].get(f"/api/proceedings/LVA/evidence{query}").status_code == 400


# --------------------------------------------------------------------------- counts


def test_counts_follow_the_privilege_side_and_scope(case):
    client, older, newer = case["client"], case["older"], case["newer"]
    court = _counts(client)
    assert (court["total"], court["unreviewed"], court["part_read"], court["undated"]) == (3, 1, 1, 2)
    assert [(u["id"], u["count"]) for u in court["uploads"]] == [(newer.id, 1), (older.id, 2)]  # newest first
    privileged = _counts(client, "privileged")
    assert (privileged["total"], privileged["unreviewed"], privileged["part_read"], privileged["undated"]) == (1, 1, 0, 1)
    assert [(u["id"], u["count"]) for u in privileged["uploads"]] == [(newer.id, 1)]
    everything = _counts(client, "all")
    assert (everything["total"], everything["unreviewed"], everything["undated"]) == (4, 2, 3)


def test_counts_never_include_another_cases_items_or_uploads(case):
    counts = _counts(case["client"], "all")
    assert case["elsewhere"].id not in [u["id"] for u in counts["uploads"]]
    assert counts["part_read"] == 1  # EV-LV-5 was part-read, but only in the other case


def test_counts_default_to_not_marked_privileged_and_refuse_unknown_sides(case):
    client = case["client"]
    assert client.get("/api/proceedings/LVA/evidence-view-counts").json()["total"] == 3
    assert client.get("/api/proceedings/LVA/evidence-view-counts?view=secret").status_code == 400


def test_reading_counts_are_personal(case):
    client = case["client"]
    client.force_login(get_user_model().objects.create_user("colleague", password="pw"))
    counts = _counts(client, "all")
    assert (counts["unreviewed"], counts["part_read"]) == (4, 0)


# --------------------------------------------------------------------------- uploads from the case


@pytest.fixture
def seeded(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


def _upload(client, text, batch):
    return client.post("/api/imports", {
        "file": SimpleUploadedFile(f"{text}.pdf", fixtures.text_pdf([[text]]), content_type="application/pdf"),
        "proceeding": "C1", "request_id": uuid.uuid4().hex, "batch": batch,
    }, format="multipart")


def test_files_added_together_share_one_upload(seeded):
    key = uuid.uuid4().hex
    first = _upload(seeded, "Synthetic batch letter one", key)
    second = _upload(seeded, "Synthetic batch letter two", key)
    assert first.status_code == 201 and second.status_code == 201, (first.content, second.content)
    batch = ImportBatch.objects.get(request_id=key)
    assert batch.entries.count() == 2
    rows = {r["label"]: r for r in seeded.get(f"/api/proceedings/C1/evidence?upload={batch.id}").json()}
    assert set(rows) == {first.json()["label"], second.json()["label"]}


def test_someone_elses_upload_key_is_refused(seeded):
    other = get_user_model().objects.create_user("someone", password="pw")
    ImportBatch.objects.create(request_id="someone-elses-batch-key", initiated_by=other)
    res = _upload(seeded, "Synthetic stray letter", "someone-elses-batch-key")
    assert res.status_code == 409
