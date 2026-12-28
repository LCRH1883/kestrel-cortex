"""A15. Kill a synthetic worker after publication, before durable cursor advancement."""

from datetime import timedelta
import os
from pathlib import Path
import subprocess
import sys

import pytest
from django.db import connection
from django.utils import timezone

from caseorg_core.ai.models import Proposal
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import user  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse

from .link_models import LinkWorkItem
from .models import LinkBasis
from .services import link_jobs
from .test_evidence_matching import receipt_case  # noqa: F401

State = LinkWorkItem.State
MANAGE = Path(__file__).resolve().parents[4] / "apps/legal/backend/manage.py"


def _worker(tmp_path, program, expected=0):
    database = connection.settings_dict["NAME"]
    assert database.startswith("test_")
    env = dict(os.environ, POSTGRES_DB=database, VAULT_DIR=str(tmp_path / "vault"),
               DATA_DIR=str(tmp_path), CASEORG_SEARCH_OLLAMA_PORT="")
    preamble = """
import os
from django.db import connection
from caseorg_legal.analysis.services import link_jobs
assert connection.settings_dict['NAME'] == os.environ['POSTGRES_DB']
from caseorg_legal.analysis.link_models import LinkWorkItem
"""
    result = subprocess.run(
        [sys.executable, str(MANAGE), "shell", "-c", preamble + program],
        capture_output=True, text=True, env=env, timeout=120,
    )
    assert result.returncode == expected, (result.stdout, result.stderr)


@pytest.mark.django_db(transaction=True)
def test_worker_death_between_publication_and_checkpoint(user, receipt_case, tmp_path):
    link_jobs.set_enabled(receipt_case, user, True)

    def work(label, pages):
        _, version, copy = make_source(user, receipt_case, label, [
            (f"R-1709 credit entry on page {page}.", "embedded") for page in range(1, pages + 1)
        ])
        return LinkWorkItem.objects.get(reading=version.extraction_runs.get()), copy

    # The first target needs a second batch. Leave the first 16 committed
    # proposals in place, with the original lease and no saved cursor.
    interrupted, _ = work("EV-1781", 18)
    cancelled, _ = work("EV-1782", 1)
    withdrawn, copy = work("EV-1783", 1)
    _worker(tmp_path, f"""
for pk in ({cancelled.pk}, {withdrawn.pk}):
    assert link_jobs._acquire(pk)
def stop_before_checkpoint(pk, lease, state, **kwargs):
    if kwargs.get('block_cursor') is not None:
        os._exit(72)
link_jobs._finish = stop_before_checkpoint
link_jobs.execute({interrupted.pk})
""", expected=72)
    interrupted.refresh_from_db()
    assert interrupted.state == State.RUNNING and not interrupted.cursor
    original = set(LinkBasis.objects.values_list("proposal_id", flat=True))
    assert len(original) == 16
    link_jobs.cancel(receipt_case, user, cancelled.pk)
    UseGrant.objects.filter(acquisition=copy).update(status=UseGrant.Status.REVOKED)
    LinkWorkItem.objects.filter(state=State.RUNNING).update(lease_until=timezone.now() - timedelta(seconds=1))
    _worker(tmp_path, f"""
link_jobs.reconcile()
for pk in ({cancelled.pk}, {withdrawn.pk}, {interrupted.pk}):
    for _ in range(8):
        link_jobs.execute(pk)
        if LinkWorkItem.objects.get(pk=pk).state != 'queued':
            break
    link_jobs.execute(pk)  # late, duplicate broker delivery
""")
    for item, state in ((interrupted, State.COMPLETE), (cancelled, State.CANCELLED), (withdrawn, State.CANCELLED)):
        item.refresh_from_db()
        assert item.state == state and item.lease_until is None
    reviews = LinkBasis.objects.filter(anchor__run_id=interrupted.reading_id)
    assert original <= set(reviews.values_list("proposal_id", flat=True))
    assert reviews.count() == LinkBasis.objects.count() == 36
    assert reviews.values("proposition_id", "anchor__page_start").distinct().count() == 36
    assert not reviews.exclude(proposal__status=Proposal.Status.PENDING).exists()
    assert not EvidenceUse.objects.filter(proceeding=receipt_case).exists()
