"""Historical scans require a fresh, scoped preview even with automation enabled."""

from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .link_models import LinkWorkItem
from .services import link_jobs
from .test_evidence_matching import receipt_case  # noqa: F401

URL = "/api/proceedings/C1/intelligence/link-runs"


def test_existing_preview_is_scoped_and_repeatable(client, user, receipt_case):
    _, version, copy = make_source(user, receipt_case, "EV-8111", [("R-1709 credited.", "embedded")])
    post = lambda data: client.post(URL, data, format="json")
    assert post({"after": 0}).status_code == 409
    link_jobs.set_enabled(receipt_case, user, True)
    preview = post({"after": 0}).json()
    assert preview["ready"] >= 1
    token = preview["token"]
    assert post({"token": token + "x"}).status_code == 409
    assert post({"after": 0, "token": token}).status_code == 400
    assert not LinkWorkItem.objects.exists()
    first = post({"token": token})
    assert first.status_code == 202
    assert LinkWorkItem.objects.filter(reading__version=version).count() == 1
    assert post({"token": token}).json()["created"] == 0
    UseGrant.objects.filter(acquisition=copy).delete()
    assert post({"token": token}).status_code == 409


def test_existing_preview_excludes_other_areas(client, user, receipt_case, monkeypatch):
    from .services import link_backfill

    monkeypatch.setattr(link_backfill, "LIMIT", 1)
    for i in range(3):
        item, _, _ = make_source(user, receipt_case, f"EV-812{i}", [("Sample.", "embedded")])
        if i == 1:
            item.area = "correspondence"
            item.save(update_fields=["area"])
    link_jobs.set_enabled(receipt_case, user, True)
    after = 0
    while after is not None:
        page = client.post(URL, {"after": after}, format="json").json()
        assert page["ready"] <= 1
        assert client.post(URL, {"token": page["token"]}, format="json").status_code == 202
        after = page["next"]
    assert not LinkWorkItem.objects.filter(reading__version__evidence_item__area="correspondence").exists()
    link_jobs.set_enabled(receipt_case, user, False)
    link_jobs.set_enabled(receipt_case, user, True)
    assert client.post(URL, {"token": page["token"]}, format="json").status_code == 409


def test_preview_selects_exact_visible_readings(client, user, receipt_case):
    for label in ("EV-8211", "EV-8212"):
        make_source(user, receipt_case, label, [("Sample.", "embedded")])
    link_jobs.set_enabled(receipt_case, user, True)
    post = lambda data: client.post(URL, data, format="json")
    page = post({"after": 0}).json()
    i = page["labels"].index("EV-8212")
    for invalid in ([], [i, i], [True], [-1], [len(page["labels"])]):
        assert post({"token": page["token"], "selected": invalid}).status_code == 400
    assert not LinkWorkItem.objects.exists()
    assert post({"token": page["token"], "selected": [i]}).json()["created"] == 1
    assert LinkWorkItem.objects.get().reading.version.evidence_item.label == "EV-8212"


def test_recovery_excludes_history_other_areas_and_cancelled_jobs(user, receipt_case):
    make_source(user, receipt_case, "EV-8220", [("Earlier.", "embedded")])
    link_jobs.set_enabled(receipt_case, user, True)
    for n in range(3):
        item, version, _ = make_source(user, receipt_case, f"EV-823{n}", [("Later.", "embedded")])
        work = LinkWorkItem.objects.get(reading__version=version)
        if n == 2:
            link_jobs.cancel(receipt_case, user, work.pk)
        else:
            work.delete()  # simulate an absent notification
        if n == 1:
            item.area = "court_documents"
            item.save(update_fields=["area"])
    for _ in range(2):
        link_jobs.reconcile()
    assert LinkWorkItem.objects.filter(state="queued").get().reading.version.evidence_item.label == "EV-8230"
    assert LinkWorkItem.objects.filter(state="cancelled").count() == 1
    link_jobs.set_enabled(receipt_case, user, False)
    link_jobs.set_enabled(receipt_case, user, True)
    link_jobs.reconcile()
    assert not LinkWorkItem.objects.filter(state="queued").exists()
