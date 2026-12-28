"""Reopen a synthetic case from an actual database and vault backup in an empty test database."""
import hashlib
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.documents.vault import blob_relative_path
from caseorg_core.platform import backups
from caseorg_core.platform.restore import restore_backup
from caseorg_core.review.models import ReviewDecision
from caseorg_core.review.services import record_decision
from caseorg_core.search.service import search
from caseorg_core.sync.s5_testing import Copies
from caseorg_legal.binders.models import BinderEdition
from caseorg_legal.binders.services import index_rows

from .models import GraphSnapshot, KeyEventReview
from .services import export_jobs, projection
from .test_snapshots import w  # noqa: F401


@pytest.mark.django_db(transaction=True)
def test_restored_analysis_matches_original(w, tmp_path, settings, monkeypatch):
    settings.VAULT_DIR = tmp_path / "source-vault"
    monkeypatch.delenv("BACKUP_EXPORT_SOCKET", raising=False)
    # Give the snapshot fixture real, content-addressed synthetic vault bytes.
    for item in EvidenceItem.objects.filter(is_synthetic=True):
        blob = item.versions.get(number=1).blob
        content = item.label.encode()
        assert hashlib.sha256(content).hexdigest() == blob.sha256
        blob.relative_path = blob_relative_path(blob.sha256)
        blob.size = len(content)
        blob.save(update_fields=["relative_path", "size"])
        path = settings.VAULT_DIR / blob.relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    for relevance in ("potentially_relevant", "relevant"):
        record_decision(item=w["v42"].evidence_item, version=w["v42"], proceeding=w["c1"],
                        user=w["user"], relevance=relevance)
    rel = w["ok_rel"]
    rel.review_status = "reviewed"
    rel.save(update_fields=["review_status"])
    monkeypatch.setattr(export_jobs, "enqueue", export_jobs.freeze)
    snap = export_jobs.create(w["c1"], w["user"], {
        "kind": "chronology", "audience": "private", "scope": {"kind": "claim", "id": "A12"},
        "binder_edition_id": w["ed1"].pk, "formats": ["json"],
    })

    def fingerprint():
        user = get_user_model().objects.get(pk=w["user"].pk)
        case = Proceeding.objects.get(code="C1")
        graph = projection.graph(projection.build(case), [f"event:{w['e1'].pk}"], 2)
        assert any(e["review_status"] == "reviewed" for e in graph["edges"])
        reviews = list(KeyEventReview.objects.filter(proceeding=case).values("priority", "reviewed_by_id", "revision"))
        assert reviews and reviews[0]["priority"] == "high"
        history = list(ReviewDecision.objects.filter(proceeding=case).order_by("pk").values_list(
            "pk", "supersedes_id", "relevance", "reviewer_id",
        ))
        assert len(history) == 2 and history[1][1] == history[0][0]
        hits = search(user, case, "Stop-work", kinds=["event"])["results"]
        assert hits
        snapshot = GraphSnapshot.objects.get(pk=snap.pk, status="ready")
        files = {f.name: hashlib.sha256(bytes(f.content)).hexdigest() for f in snapshot.files.all()}
        assert "snapshot.json" in files
        edition = BinderEdition.objects.get(pk=w["ed1"].pk)
        leaves = index_rows(case, edition)
        assert leaves
        audit = list(AuditEvent.objects.filter(action=export_jobs.AUDIT_EXPORT_READY).values_list("pk", flat=True))
        assert audit
        client = APIClient()
        client.force_authenticate(user)
        response = client.get("/api/proceedings/C1/evidence/EV-0042/versions/1/file")
        assert response.status_code == 200
        content = b"".join(response.streaming_content)
        assert hashlib.sha256(content).hexdigest() == w["v42"].blob.sha256
        return graph, reviews, history, hits, files, leaves, audit, content

    before = fingerprint()
    backup_dir = tmp_path / "backups"
    record = backups.create_backup(output_dir=backup_dir)
    copies = Copies("map_" + uuid.uuid4().hex[:8])
    try:
        empty = copies.empty("restored")
        with copies.on(empty):
            settings.VAULT_DIR = tmp_path / "restored-vault"
            outcome = restore_backup(backup_dir / record.filename, yes=True)
            assert outcome["restored"] and outcome["extracted_vault_files"] > 0
            connection.close()
            with connection.cursor() as cursor:
                cursor.execute("REINDEX TABLE extraction_sourceblock")
                cursor.execute("REINDEX TABLE chronology_event")
            assert fingerprint() == before
    finally:
        copies.drop()
