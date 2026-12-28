"""Durable deterministic matching has local consent, cancellation and lease fencing."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .link_models import LinkAutomation, LinkWorkItem
from .models import FactualProposition, LinkBasis
from .services import link_jobs
from .test_evidence_matching import receipt_case  # noqa: F401

State = LinkWorkItem.State
SETTINGS_URL = "/api/proceedings/C1/intelligence/link-settings"


def _finish_work(work, limit=10):
    for _ in range(limit):
        if work.state != State.QUEUED:
            break
        link_jobs.execute(work.pk)
        work.refresh_from_db()
    return work.state


def test_opted_in_reading_and_changed_target_queue_without_duplicates(user, client, receipt_case):
    assert client.get(SETTINGS_URL).json()["enabled"] is False
    make_source(user, receipt_case, "EV-1741", [("R-1741 credited at 11:32.", "embedded")])
    assert not LinkWorkItem.objects.exists()
    assert client.put(SETTINGS_URL, {"enabled": True}, format="json").json()["enabled"] is True
    assert not LinkWorkItem.objects.exists()

    _, version, _ = make_source(user, receipt_case, "EV-1742", [("R-1709 credited at 11:32.", "embedded")])
    run = version.extraction_runs.get()
    work = LinkWorkItem.objects.get(reading=run)
    run.save(update_fields=["status"])
    assert LinkWorkItem.objects.filter(reading=run).count() == 1
    assert _finish_work(work) == State.COMPLETE
    link_jobs.execute(work.pk)
    assert LinkBasis.objects.filter(proposition__local_id="P1709", anchor__version=version).count() == 1

    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    fact.text = fact.text.replace("R-1709", "R-1741")
    fact.save(update_fields=["text"])
    target_work = LinkWorkItem.objects.get(target__proposition=fact)
    fact.save(update_fields=["text"])
    assert LinkWorkItem.objects.filter(target__proposition=fact).count() == 1
    assert _finish_work(target_work, limit=30) == State.COMPLETE
    assert LinkBasis.objects.filter(proposition=fact, anchor__version__evidence_item__label="EV-1741").count() == 1


def test_cancel_and_revocation_fence_publication(user, client, receipt_case, monkeypatch):
    link_jobs.set_enabled(receipt_case, user, True)
    _, version, copy = make_source(user, receipt_case, "EV-1743", [("R-1709 credited at 11:32.", "embedded")])
    work = LinkWorkItem.objects.get(reading=version.extraction_runs.get())
    real_match = link_jobs.find_evidence

    def stop_then_match(*args, **kwargs):
        assert link_jobs.cancel(receipt_case, user, work.pk)["state"] == State.CANCELLED
        return real_match(*args, **kwargs)

    monkeypatch.setattr(link_jobs, "find_evidence", stop_then_match)
    assert _finish_work(work) == State.CANCELLED
    assert not LinkBasis.objects.filter(anchor__version=version).exists()
    monkeypatch.setattr(link_jobs, "find_evidence", real_match)

    _, version, copy = make_source(user, receipt_case, "EV-1744", [("R-1709 credited at 11:32.", "embedded")])
    work = LinkWorkItem.objects.get(reading=version.extraction_runs.get())
    UseGrant.objects.filter(acquisition=copy).update(status=UseGrant.Status.REVOKED)
    assert _finish_work(work) == State.CANCELLED
    assert not LinkBasis.objects.filter(anchor__version=version).exists()


def test_expired_lease_is_recovered_and_each_actor_opts_in_separately(user, client, receipt_case):
    second = get_user_model().objects.create_user(username="other-matcher")
    link_jobs.set_enabled(receipt_case, user, True)
    link_jobs.set_enabled(receipt_case, second, True)
    _, version, _ = make_source(user, receipt_case, "EV-1745", [("R-1709 credited.", "embedded")])
    work = LinkWorkItem.objects.get(automation__actor=user, reading=version.extraction_runs.get())
    other_work = LinkWorkItem.objects.get(automation__actor=second, reading=work.reading)

    wrong_actor = client.post(f"/api/proceedings/C1/intelligence/link-runs/{other_work.pk}/cancel", {}, format="json")
    assert wrong_actor.status_code == 404
    expired = timezone.now() - timedelta(seconds=1)
    LinkWorkItem.objects.filter(pk=work.pk).update(state=State.RUNNING, lease_until=expired, attempts=1)
    link_jobs.reconcile()
    work.refresh_from_db()
    assert work.state == State.QUEUED
    _, _, fresh = link_jobs._acquire(work.pk)
    link_jobs._finish(work.pk, expired, State.COMPLETE)
    work.refresh_from_db()
    assert work.state == State.RUNNING and work.lease_until == fresh

    disabled = client.put(SETTINGS_URL, {"enabled": False}, format="json")
    assert disabled.json()["cancelled"] == 1
    work.refresh_from_db()
    other_work.refresh_from_db()
    assert work.state == State.CANCELLED and other_work.state == State.QUEUED
    assert LinkAutomation.objects.get(proceeding=receipt_case, actor=second).enabled


def test_disabled_pack_prevents_new_work(user, client, receipt_case, settings):
    link_jobs.set_enabled(receipt_case, user, True)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"evidence-linking"}
    make_source(user, receipt_case, "EV-1748", [("R-1709 credited.", "embedded")])
    assert client.get(SETTINGS_URL).json()["disabled"] is True
    assert not LinkWorkItem.objects.exists()
    assert client.put(SETTINGS_URL, {"enabled": True}, format="json").status_code == 503


def test_late_litigation_approval_queues_only_opted_in_actors_in_the_case(user, client, receipt_case):
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.citations.testing import grant
    from caseorg_core.review.grants import approve

    linked = Proceeding.objects.get(code="C2")
    item, version, _ = make_source(user, linked, "EV-1753", [("R-1709 credited at 11:32.", "embedded")])
    run = version.extraction_runs.get()
    opted_out = get_user_model().objects.create_user(username="matcher-opted-out")
    link_jobs.set_enabled(receipt_case, user, True)
    link_jobs.set_enabled(receipt_case, opted_out, False)
    link_jobs.set_enabled(linked, user, True)

    copy = grant(user, receipt_case, item, version.blob, status=UseGrant.Status.PENDING)
    access = UseGrant.objects.get(acquisition=copy)
    UseGrant.objects.create(
        acquisition=copy, proceeding=receipt_case, purpose=UseGrant.Purpose.HEARING, status=UseGrant.Status.APPROVED,
    )
    assert not LinkWorkItem.objects.exists()
    approve(access, reason="Approved for synthetic case work", user=user)
    work = LinkWorkItem.objects.get()
    assert work.reading_id == run.pk
    assert (work.automation.actor_id, work.automation.proceeding_id) == (user.pk, receipt_case.pk)
    access.refresh_from_db()
    access.save(update_fields=["status"])
    assert LinkWorkItem.objects.count() == 1
    assert client.get(SETTINGS_URL).json()["recent"] == [{"id": work.pk, "state": State.QUEUED}]
    assert _finish_work(work) == State.COMPLETE
    assert LinkBasis.objects.filter(proceeding=receipt_case, anchor__version=version).count() == 2


def test_reapproval_replaces_the_grant_epoch_and_hides_revoked_activity(user, client, receipt_case, monkeypatch):
    from caseorg_core.review.grants import approve, revoke

    link_jobs.set_enabled(receipt_case, user, True)
    _, version, copy = make_source(user, receipt_case, "EV-1754", [("R-1709 credited at 11:32.", "embedded")])
    access = UseGrant.objects.get(acquisition=copy)
    old = LinkWorkItem.objects.get()
    url = f"/api/proceedings/C1/intelligence/link-runs/{old.pk}"
    real_match = link_jobs.find_evidence

    def regrant_during_scan(*args, **kwargs):
        revoke(access, reason="Withdrew synthetic permission", user=user)
        hidden = client.get(SETTINGS_URL).json()
        assert hidden["queued"] == hidden["running"] == 0
        assert hidden["recent"] == []
        assert client.get(url).status_code == 404
        assert client.post(url + "/cancel", {}, format="json").status_code == 404
        approve(access, reason="Restored synthetic permission", user=user)
        return real_match(*args, **kwargs)

    monkeypatch.setattr(link_jobs, "find_evidence", regrant_during_scan)
    assert _finish_work(old) == State.CANCELLED
    assert not LinkBasis.objects.filter(anchor__version=version).exists()
    monkeypatch.setattr(link_jobs, "find_evidence", real_match)
    replacement = LinkWorkItem.objects.exclude(pk=old.pk).get()
    assert replacement.reading_id == old.reading_id and replacement.request_key != old.request_key
    assert _finish_work(replacement) == State.COMPLETE
    assert LinkBasis.objects.filter(anchor__version=version, proposition__local_id="P1709").count() == 1

    revoke(access, reason="Withdrew synthetic permission again", user=user)
    assert client.get(SETTINGS_URL).json()["complete"] == 0
    approve(access, reason="Restored synthetic permission again", user=user)
    latest = LinkWorkItem.objects.latest("pk")
    assert _finish_work(latest) == State.COMPLETE
    assert LinkBasis.objects.filter(anchor__version=version, proposition__local_id="P1709").count() == 1


def test_retry_preserves_cursor_checks_grant_and_requires_current_consent(user, client, receipt_case):
    link_jobs.set_enabled(receipt_case, user, True)
    _, version, copy = make_source(user, receipt_case, "EV-1758", [("R-1709 credited.", "embedded")])
    work = LinkWorkItem.objects.get(reading=version.extraction_runs.get())
    url = f"/api/proceedings/C1/intelligence/link-runs/{work.pk}/retry"
    LinkWorkItem.objects.filter(pk=work.pk).update(state=State.FAILED, attempts=3, cursor=7, reason="worker_error")
    assert client.post(url, {}, format="json").json()["state"] == State.QUEUED
    work.refresh_from_db()
    assert (work.cursor, work.attempts, work.reason) == (7, 0, "")
    assert client.post(url, {}, format="json").status_code == 409
    LinkWorkItem.objects.filter(pk=work.pk).update(state=State.FAILED)
    link_jobs.set_enabled(receipt_case, user, False)
    link_jobs.set_enabled(receipt_case, user, True)
    assert client.post(url, {}, format="json").status_code == 409
    UseGrant.objects.filter(acquisition=copy).update(status="revoked")
    assert client.post(url, {}, format="json").status_code == 404


def test_withdrawn_claim_hides_target_work(user, client, receipt_case):
    from caseorg_core.cases.models import ClaimIssue

    link_jobs.set_enabled(receipt_case, user, True)
    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    fact.save(update_fields=["text"])
    work = LinkWorkItem.objects.get(target__proposition=fact)
    assert client.get(SETTINGS_URL).json()["queued"] == 1
    ClaimIssue.objects.filter(pk=work.target.claim_id).update(status=ClaimIssue.Status.WITHDRAWN)
    assert client.get(SETTINGS_URL).json()["queued"] == 0
    assert client.get(f"/api/proceedings/C1/intelligence/link-runs/{work.pk}").status_code == 404


def test_existing_worker_matches_named_documents_and_negation_without_accepting(user, receipt_case):
    from caseorg_legal.arguments.models import EvidenceUse

    fact = FactualProposition.objects.get(proceeding=receipt_case, local_id="P1709")
    fact.text = "Dana signed the Maple Annex Agreement."
    fact.save(update_fields=["text"])
    link_jobs.set_enabled(receipt_case, user, True)
    _, version, copy = make_source(user, receipt_case, "EV-1987", [
        (fact.text, "embedded"),
        ("Dana did not sign the Maple Annex Agreement.", "embedded"),
        ("Dana signed the Elm Annex Agreement.", "embedded"),
    ])
    work = LinkWorkItem.objects.get(reading=version.extraction_runs.get())
    assert _finish_work(work) == State.COMPLETE
    link_jobs.execute(work.pk)
    bases = LinkBasis.objects.filter(proposition=fact, acquisition=copy).order_by("anchor__page_start")
    assert list(bases.values_list("direction", flat=True)) == ["supports", "contradicts"]
    assert not EvidenceUse.objects.exists()
