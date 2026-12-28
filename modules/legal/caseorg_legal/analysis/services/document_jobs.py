"""Resumable document work with short leases and atomic, idempotent publication.

Each job runs one operation over its sources: statement rows, or name and date candidates. Both share the lease, cursor,
permission and recovery rules below and differ only in the blocks they read and the rows they publish.
"""

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django_q.tasks import async_task
from rest_framework.exceptions import ValidationError

from caseorg_core import audit
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.extraction import jobs as extraction
from caseorg_core.extraction.pdf import StepFailed
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.review import policy

from ..document_models import DocumentJob, DocumentJobItem, DocumentRow
from ..mention_models import MentionRow
from . import mention_scan
from .transactions import EARLIER_RULES, PDF_RULE, RULE, rows_for

ACTIVE = ("queued", "running", "waiting")
TASK = "caseorg_legal.analysis.services.document_jobs.execute"
REASONS = {
    "source_changed": "Source or tool changed. Start a new analysis.",
    "waiting_for_text": "Waiting for text",
    "unsupported": "Unsupported source",
    "locked": "Request an unlocked PDF and import it as a new version.",
    "volume_offline": "Reconnect the source drive, then retry.",
    "source_missing": "Check the evidence drive and original file, then retry.",
    "source_review": "Review source processing",
    "source_failed": "Source reading failed",
    "source_unavailable": "Check source processing",
    "reading_unavailable": "Reading unavailable",
    "reading_changed": "Reading changed. Start a new analysis.",
    "waiting_for_drive": "Reconnect the source drive",
    "integrity": "Check the integrity of the reading copy",
    "parser_timeout": "Table processing timed out",
    "processing_failed": "Could not process this reading",
    "worker_timeout": "Worker timed out",
    "feature_disabled": "Document analysis disabled. Retry after re-enabling.",
}
REASON_CODES = {message: code for code, message in REASONS.items()}


@dataclass(frozen=True)
class Operation:
    feature: rollout.Feature
    rule: str
    kinds: tuple[str, ...]
    refused: str  # what to say when a selected source is of another kind
    blocks: Callable  # item -> the reading's blocks this operation reads
    size: Callable  # item -> blocks per batch
    rows: Callable  # (item, batch) -> (rows to publish, the item's new mapping)
    model: type


# Producers are looked up when a batch runs, so a worker test can replace this module's rows_for.
OPERATIONS = {
    "statements": Operation(rollout.Feature.TABLES, RULE, ("csv", "xlsx", "pdf"),
                            "Select PDF, CSV or Excel (.xlsx) documents.",
                            lambda item: item.run.blocks.all(),
                            lambda item: 5 if item.version.kind == "pdf" else 500,
                            lambda item, batch: rows_for(item, batch), DocumentRow),
    "mentions": Operation(rollout.Feature.ENTITY_MATCHING, mention_scan.RULE, mention_scan.KINDS,
                          "Select PDF, Word, HTML, Markdown or email documents to find names and dates.",
                          mention_scan.blocks, mention_scan.size,
                          lambda item, batch: mention_scan.rows_for(item, batch), MentionRow),
}


def is_disabled(operation):
    op = OPERATIONS.get(operation)
    return op is not None and not rollout.enabled(op.feature)


def _current_rule(operation, kind):
    if operation == "statements" and kind == "pdf":
        return PDF_RULE
    spec = OPERATIONS.get(operation)
    return spec.rule if spec else None


def rule_for(item):
    """The rule an item must still match to resume, publish or be reviewed. An unknown operation never matches."""
    current = _current_rule(item.operation, item.version.kind)
    # Completed runs retain citable stored rows. An older partial run must
    # restart because PDF table locators can change between grid versions.
    if item.operation == "statements" and item.state == "completed" and (
            item.rule in EARLIER_RULES or (current == PDF_RULE and item.rule == RULE)):
        return item.rule
    return current


def reason_code(item):
    return REASON_CODES.get(item.reason, "source_unavailable") if item.reason else ""


def can_retry(item):
    return item.state == "failed" and not is_disabled(item.operation) and reason_code(item) not in {
        "unsupported", "locked", "source_changed", "reading_changed", "reading_unavailable", "integrity",
    }


def _reading_issue(run):
    if run is None:
        return "source_unavailable"
    if run.failed_step in ("volume_offline", "source_missing", "locked"):
        return run.failed_step
    if run.failed_step in ("open", "ocr") and run.error.startswith("PDF is encrypted"):
        return "locked"  # Earlier readers only recorded the operation and a message.
    if run.failed_step == "verify":
        return "integrity"
    return {"unsupported": "unsupported", "needs_review": "source_review",
            "failed": "source_failed"}.get(run.status, "source_unavailable")


def allowed(job, version):
    return (job.actor.is_active and scope.visible_versions(job.proceeding, version.evidence_item)
            .filter(pk=version.pk).exists()
            and policy.decide(job.actor, job.proceeding, version=version, destination=policy.UI).allowed)


def log(job, action, operation="statements", **detail):
    area = "documents" if operation == "statements" else operation
    return audit.record(job.actor, f"analysis.{area}_{action}", proceeding=job.proceeding,
                        target=("document job", str(job.pk), ""), detail=detail)


def enqueue(pk):
    transaction.on_commit(lambda: async_task(TASK, pk), robust=True)


def reading_finished(sender, instance, raw=False, **kwargs):
    """Wake local jobs after publication. Never queue work for a rolled-back extraction."""
    if raw or instance.status not in ("ready", "needs_review", "failed", "unsupported"):
        return
    version_id = instance.version_id

    def resume():
        with transaction.atomic():
            # Include queued items in the lock so a worker about to enter 'waiting' cannot miss this event.
            items = DocumentJobItem.objects.select_for_update().filter(
                version_id=version_id, run__isnull=True, state__in=["queued", "waiting"]
            ).order_by("pk")
            for item in items:
                if item.state == "waiting":
                    _state(item, "queued")

    transaction.on_commit(resume, robust=True)


@transaction.atomic
def start(actor, proceeding, request_id, sources, operation="statements"):
    if not actor.is_authenticated or not actor.is_active:
        raise Http404
    op = OPERATIONS[operation]
    if is_disabled(operation):
        raise ValidationError({"detail": REASONS["feature_disabled"]})
    versions = scope.versions_or_404(proceeding, [(s["label"], s["version"]) for s in sources])
    for source, version in zip(sources, versions):
        if version.kind not in op.kinds:
            raise ValidationError({"detail": op.refused})
        if operation != "statements" and "options" in source:
            raise ValidationError({"detail": "Finding names and dates takes no layout options."})
        if "pdf" in source.get("options", {}) and version.kind != "pdf":
            raise ValidationError({"detail": "Only PDFs support crop and column boundaries."})
    ids = [v.pk for v in versions]
    if len(ids) != len(set(ids)):
        raise ValidationError({"detail": "Select each document version only once."})
    configs = [s.get("options", {}) for s in sources]
    selection = [(v.pk, v.blob.sha256, config) for v, config in zip(versions, configs)]
    # Statement requests keep their earlier fingerprint, so replaying one from before mentions existed still matches.
    payload = [op.rule, selection] if operation == "statements" else [op.rule, operation, selection]
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    job, created = DocumentJob.objects.get_or_create(
        actor=actor, proceeding=proceeding, request_id=request_id, defaults={"fingerprint": fingerprint})
    if not created and (job.fingerprint != fingerprint or
                        list(job.items.order_by("pk").values_list("version_id", "operation"))
                        != [(pk, operation) for pk in ids]):
        raise ValidationError({"detail": "Request already used for another selection."})
    if created:
        readings = current_run_ids(ids)
        # A scan keeps the names approved now for its whole run, so every batch and retry offers the same people.
        mapping, frozen = mention_scan.frozen(proceeding) if operation == "mentions" else ({}, None)
        items = DocumentJobItem.objects.bulk_create([
            DocumentJobItem(job=job, version=version, run_id=readings.get(version.pk), operation=operation,
                            source_hash=version.blob.sha256,
                            rule=_current_rule(operation, version.kind),
                            mapping=dict(mapping),
                            options=dict(frozen) if frozen is not None else options)
            for version, options in zip(versions, configs)
        ])
        for item in items:
            enqueue(item.pk)
        log(job, "started", operation, count=len(ids))
    return job


def _state(item, state, issue=""):
    item.state, item.reason, item.lease = state, REASONS[issue] if issue else "", None
    item.save()
    if state == "queued":
        enqueue(item.pk)
    if state == "failed":
        log(item.job, "failed", item.operation, reason=item.reason, code=issue)


def _locked(pk):
    return DocumentJobItem.objects.select_for_update(of=("self",)).select_related(
        "job__actor", "job__proceeding", "version__evidence_item", "version__blob", "run__rendition__blob"
    ).filter(pk=pk).first()


def execute(pk):
    with transaction.atomic():
        item = _locked(pk)
        if not item or item.state not in ("queued", "waiting"):
            return
        if not allowed(item.job, item.version):
            return _state(item, "cancelled")
        if is_disabled(item.operation):
            return _state(item, "failed", "feature_disabled")
        if item.rule != rule_for(item) or item.source_hash != item.version.blob.sha256:
            return _state(item, "failed", "source_changed")
        if not item.run_id:
            runs = item.version.extraction_runs
            item.run = runs.filter(status="ready").order_by("finished_at", "generation").first()
            if not item.run:
                if runs.filter(status__in=["pending", "running"]).exists():
                    return _state(item, "waiting", "waiting_for_text")
                # Extraction may have committed between the two queries.
                if runs.filter(status="ready").exists():
                    return _state(item, "queued")
                latest = runs.order_by("-generation").first()
                return _state(item, "failed", _reading_issue(latest))
        if item.run.version_id != item.version_id or item.run.status != "ready":
            return _state(item, "failed", "reading_unavailable")
        item.lease = lease = uuid.uuid4()
        item.state = "running"
        item.attempts += 1
        item.save()

    try:
        op = OPERATIONS[item.operation]
        size = op.size(item)
        blocks = list(op.blocks(item).filter(order__gt=item.cursor).order_by("order")[:size + 1])
        batch = blocks[:size]
        rows, mapping = op.rows(item, batch)
        with transaction.atomic():
            current = _locked(pk)
            if not current or current.state != "running" or current.lease != lease:
                return
            if not allowed(current.job, current.version):
                return _state(current, "cancelled")
            if (current.run_id != item.run_id or current.version.blob.sha256 != item.source_hash
                    or current.source_hash != item.source_hash or current.version_id != item.version_id
                    or current.rule != rule_for(current) or current.operation != item.operation
                    or current.cursor != item.cursor
                    or current.options != item.options or current.run.status != "ready"):
                return _state(current, "failed", "reading_changed")
            op.model.objects.bulk_create(rows, batch_size=100)
            current.preview = item.preview
            if batch:
                current.cursor = batch[-1].order
            current.attempts = 0
            current.mapping = mapping
            _state(current, "queued" if len(blocks) > size else "completed")
    except Exception as error:
        with transaction.atomic():
            current = _locked(pk)
            if current and current.state == "running" and current.lease == lease:
                if isinstance(error, (VolumeOffline, FileNotFoundError)):
                    current.attempts -= 1  # A disconnected drive does not consume the failure budget.
                    _state(current, "waiting", "waiting_for_drive")
                elif isinstance(error, StepFailed):
                    _state(current, "failed", "integrity")
                elif isinstance(error, TimeoutError):
                    _state(current, "failed", "parser_timeout")
                elif current.attempts < 3 and isinstance(error, OSError):
                    _state(current, "queued")
                else:
                    _state(current, "failed", "processing_failed")


def _active_ids():
    # The ORM broker can recycle its connection after an on-commit enqueue. Never
    # leave a server-side cursor open across that boundary. Skip newer submissions.
    active = DocumentJobItem.objects.filter(state__in=ACTIVE).order_by("pk").values_list("pk", flat=True)
    last = active.last()
    after = 0
    while last and after < last:
        page = list(active.filter(pk__gt=after, pk__lte=last)[:100])
        if not page:
            return
        yield from page
        after = page[-1]


def reconcile():
    cutoff = timezone.now() - timedelta(minutes=18)
    for pk in _active_ids():
        with transaction.atomic():
            item = _locked(pk)
            if not item or item.state not in ACTIVE:
                continue
            if item.state == "running" and item.updated_at >= cutoff:
                continue
            if is_disabled(item.operation):
                _state(item, "failed", "feature_disabled")
            elif item.state != "running":
                enqueue(pk)
            elif item.attempts >= 3:
                _state(item, "failed", "worker_timeout")
            else:
                _state(item, "queued")


@transaction.atomic
def change(job, action):
    changed = 0
    items = list(job.items.select_for_update().order_by("pk"))
    visible = scope.all_visible_versions(job.proceeding).filter(pk__in=[item.version_id for item in items])
    if not job.actor.is_active or visible.count() != len(items):
        raise Http404
    if action == "retry":
        if any(is_disabled(item.operation) for item in items):
            raise ValidationError({"detail": REASONS["feature_disabled"]})
        ids = [item.version_id for item in items if not item.run_id and can_retry(item)]
        # Jobs may have selected the same versions in opposite orders. Lock versions consistently.
        list(DocumentVersion.objects.select_for_update().filter(pk__in=ids).order_by("pk").values_list("pk", flat=True))
    for item in items:
        if action == "cancel" and item.state in ACTIVE:
            _state(item, "cancelled")
            changed += 1
        if action == "retry" and can_retry(item):
            if not item.run_id:
                # Two jobs can share a failed reading. Queue at most one replacement
                # and leave a newly successful or already running generation alone.
                runs = item.version.extraction_runs
                if not runs.filter(status__in=["ready", "pending", "running"]).exists():
                    latest = runs.order_by("-generation").first()
                    if latest and latest.status in ("failed", "needs_review"):
                        extraction.retry(latest)
            item.attempts = 0
            _state(item, "queued")
            changed += 1
    if changed:
        log(job, action, items[0].operation, count=changed)
