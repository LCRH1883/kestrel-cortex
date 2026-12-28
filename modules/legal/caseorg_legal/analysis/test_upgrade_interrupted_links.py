"""An interrupted upgrade keeps the accepted R-1709 evidence link exactly. Synthetic data only.

Seeds the R-1709 receipt case through the real find-evidence and accept flow: the ledger credit on row
``s1:r2`` is accepted (EvidenceUse + LinkBasis + acquisition + pinned anchor) and the PDF credit stays a
pending proposal. Then the core helpers roll sync, analysis and arguments back by one migration, SIGKILL a
child ``manage.py upgrade`` in the middle of the plan, and either resume or ``upgrade --restore-pending``.
"""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql

from caseorg_core.ai.models import Proposal
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents import vault
from caseorg_core.documents.models import Acquisition
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.platform import upgrade, version
from caseorg_core.platform.test_upgrade import REAL_SCHEMA_STATE, _exit_code
from caseorg_core.platform.test_upgrade_interrupted import (
    STRAY_TABLE,
    _old_targets,
    _run_and_kill,
    _same_tables,
    snapshot,
)
from caseorg_core.sync.models import SyncIdentity
from caseorg_legal.arguments.models import EvidenceUse

from .models import LinkBasis
from .test_evidence_matching import FIXTURES, _search, create_receipt_case


def _uuid(obj) -> str:
    return str(SyncIdentity.objects.get(table_name=obj._meta.db_table, row_pk=str(obj.pk)).uuid)


def _link_state(case) -> dict:
    uses = list(EvidenceUse.objects.filter(proceeding=case, proposition__local_id="P1709"))
    assert len(uses) == 1, "exactly one accepted use, no duplicate"
    use = uses[0]
    basis = LinkBasis.objects.get(anchor_id=use.anchor_id, proposition_id=use.proposition_id)
    anchor, acquisition = Anchor.objects.get(pk=use.anchor_id), Acquisition.objects.get(pk=use.acquisition_id)
    pending = list(Proposal.objects.filter(proceeding=case, status=Proposal.Status.PENDING).values())
    return {
        "uuids": {name: _uuid(obj) for name, obj in
                  (("use", use), ("basis", basis), ("acquisition", acquisition), ("anchor", anchor))},
        "use": EvidenceUse.objects.values().get(pk=use.pk),
        "basis": LinkBasis.objects.values().get(pk=basis.pk),
        "anchor": Anchor.objects.values().get(pk=anchor.pk),
        "acquisition": Acquisition.objects.values().get(pk=acquisition.pk),
        "quote": anchor.quote,
        "review_status": use.review_status,
        "pending": pending,
        "bases": LinkBasis.objects.filter(proceeding=case).count(),
    }


@pytest.fixture
def accepted_link(user, client, settings, tmp_path):  # noqa: F811
    assert connection.settings_dict["NAME"].startswith("test_")
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    case = create_receipt_case(user)
    ledger = ingest(user, (FIXTURES / "ledger.csv").read_bytes(), "ledger.csv")
    assert process(ledger).status == "ready"
    _, pdf_version, _ = make_source(user, case, "EV-1713", [("First credit\nR-1709 CAD 3500.00 11:32", "ocr")])
    # The upgrade refuses a vault with missing or damaged files.
    assert vault.verify(pdf_version.blob)
    candidates = _search(client)["candidates"]
    credit, = [row for row in candidates if row["label"] == ledger.evidence_item.label]
    assert credit["locator"]["block_key"] == "s1:r2"
    pending, = [row for row in candidates if row["label"] == "EV-1713"]
    accepted = client.post(f"/api/proceedings/C1/ai/proposals/{credit['proposal_id']}/accept", {}, format="json")
    assert accepted.status_code == 200, accepted.content
    EvidenceUse.objects.filter(proceeding=case).update(review_status=EvidenceUse.ReviewStatus.REVIEWED)
    assert Proposal.objects.get(pk=pending["proposal_id"]).status == Proposal.Status.PENDING

    before = _link_state(case)
    assert before["quote"] == credit["quote"] and "11:32" in before["quote"]
    assert before["review_status"] == EvidenceUse.ReviewStatus.REVIEWED
    assert len(before["pending"]) == 1 and before["bases"] == 2
    MigrationExecutor(connection).migrate(_old_targets())
    try:
        assert REAL_SCHEMA_STATE()["status"] == version.NEEDS_UPGRADE
        tables = snapshot()
        assert tables["analysis_linkbasis"][0] == 2 and tables["arguments_evidenceuse"][0] == 1
        yield case, before, tables
    finally:
        with connection.cursor() as cur:
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(STRAY_TABLE)))
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True)
def test_killed_upgrade_resumes_with_the_accepted_link_intact(accepted_link, tmp_path):
    case, before, tables = accepted_link
    _run_and_kill(tmp_path, atomic=False)
    pending_point = upgrade.pending_restore_point()
    assert pending_point is not None

    result = upgrade.run_upgrade()

    assert result.code == upgrade.OK, result.message
    assert result.restore_point == str(pending_point)
    assert REAL_SCHEMA_STATE()["status"] == version.UP_TO_DATE
    _same_tables(tables, snapshot(), new_tables_allowed=True)
    assert _link_state(case) == before
    assert upgrade.run_upgrade().status == "skipped"  # idempotent
    assert _link_state(case) == before


@pytest.mark.django_db(transaction=True)
def test_killed_upgrade_restore_pending_keeps_the_accepted_link(accepted_link, tmp_path):
    case, before, tables = accepted_link
    schema_before = REAL_SCHEMA_STATE()["fingerprint"]
    _run_and_kill(tmp_path, atomic=False)

    assert _exit_code("upgrade", "--restore-pending") == upgrade.RESTORED

    assert REAL_SCHEMA_STATE()["fingerprint"] == schema_before
    assert STRAY_TABLE not in connection.introspection.table_names()
    _same_tables(tables, snapshot(), new_tables_allowed=False)
    assert _link_state(case) == before
    result = upgrade.run_upgrade()  # the next start upgrades from the restored state
    assert result.code == upgrade.OK, result.message
    assert _link_state(case) == before
