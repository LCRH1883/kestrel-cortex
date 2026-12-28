"""A mail processing job is separate from the published email text and fixed PDF."""

from caseorg_core.citations import services
from caseorg_core.correspondence import fixtures as mail_fixtures

from . import jobs
from .models import ExtractionRun
from .tests import base, client, ingest, user  # noqa: F401


def test_redelivery_of_mail_work_does_not_supersede_the_only_email_reading(client, user):
    version = ingest(user, mail_fixtures.email_a(), "mail.eml")
    dispatch = version.extraction_runs.get()
    assert jobs.run_extraction(dispatch.id) == ExtractionRun.Status.READY
    ready = services.current_run(version)
    block = ready.blocks.filter(page__isnull=False).exclude(text="").order_by("order").first()
    segment = services.Segment(page=block.page, start=0, end=len(block.text))
    anchor = services.create_text_anchor(version=version, user=user, segments=[segment])
    repeated = jobs.retry(dispatch)
    assert jobs.run_extraction(repeated.pk) == ExtractionRun.Status.READY
    for params in ({}, {"anchor": anchor.pk}):
        reader = client.get(f"{base(version)}/reader", params).json()
        assert reader["run"]["id"] == ready.pk
        assert not reader["historical"] and reader["citable"]
        assert reader["blocks"] and reader["rendition"]["id"] == ready.rendition_id
        assert client.get(f"{base(version)}/text", params).json()["run"]["id"] == ready.pk
    assert services.current_run(version) == ready
    assert services.current_run_ids([version.pk]) == {version.pk: ready.pk}
    assert services.create_text_anchor(version=version, user=user, segments=[segment]).run_id == ready.pk


def test_mail_without_a_fixed_pdf_keeps_its_text_read_only_and_uncitable(client, user, monkeypatch):
    import pytest

    from caseorg_core.correspondence.services import pdf_render

    def unavailable(*args, **kwargs):
        raise RuntimeError("Synthetic conversion failure")

    monkeypatch.setattr(pdf_render, "build_email_pdf", unavailable)
    version = ingest(user, mail_fixtures.email_b(), "no-render.eml")
    assert jobs.run_extraction(version.extraction_runs.get().pk) == ExtractionRun.Status.READY
    reader = client.get(f"{base(version)}/reader").json()
    assert reader["blocks"] and not any(row["key"] for row in reader["blocks"])
    assert not reader["rendition"] and not reader["citable"]
    with pytest.raises(services.AnchorError, match="section key"):
        services.create_text_anchor(version=version, user=user, segments=[services.Segment(block="", end=1)])
