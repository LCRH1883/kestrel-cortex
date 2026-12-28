"""Opt-in, resumable literal matching. Workers publish proposals under a fresh lease."""

from datetime import timedelta
from hashlib import sha256

from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.platform.document_intelligence import Feature, enabled

from ..link_models import LinkAutomation, LinkWorkItem
from ..models import ElementProposition, ReviewStatus
from . import timeline_discovery
from .common import AnalysisError
from .evidence_matching import find_evidence
from .link_copy_selection import eligible_copies, eligible_versions
from .link_targets import read_claim_targets
from .propositions import visible_propositions

TASK = "caseorg_legal.analysis.services.link_jobs.execute"
State = LinkWorkItem.State
ACTIVE = (State.QUEUED, State.RUNNING)
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3
RECONCILE_BATCH = 100
# Reading jobs first page through target pairs, then reuse the block cursor
# for timeline discovery. Reserve the largest bigint as the phase marker.
TIMELINE_CURSOR = (1 << 63) - 1


class LeaseLost(Exception):
    """The item was stopped or another worker now owns it."""


def _enqueue(pk):
    transaction.on_commit(lambda: async_task(TASK, pk), robust=True)


def _available(config):
    return (
        enabled(Feature.EVIDENCE_LINKING) and config.enabled and config.actor_id
        and config.actor.is_active and config.proceeding.trashed_at is None
    )


def _automatic_versions(proceeding):
    return eligible_versions(proceeding).filter(evidence_item__area="")


def _visible_work(proceeding, actor):
    targets = ElementProposition.objects.filter(claim__proceeding=proceeding, proposition__proceeding=proceeding).exclude(
        Q(claim__status__in=ClaimIssue.NOT_ADVANCED) | Q(review_status=ReviewStatus.REJECTED)
        | Q(proposition__review_status=ReviewStatus.REJECTED)
    ).filter(proposition__in=visible_propositions(proceeding))
    return LinkWorkItem.objects.filter(
        automation__proceeding=proceeding, automation__actor=actor,
    ).filter(Q(target__in=targets) | Q(reading__version_id__in=_automatic_versions(proceeding).values("pk")))


def settings_payload(proceeding, actor):
    record = LinkAutomation.objects.filter(proceeding=proceeding, actor=actor).first()
    items = _visible_work(proceeding, actor)
    counts = dict(items.values("state").annotate(total=Count("pk")).values_list("state", "total"))
    return {
        "enabled": bool(record and record.enabled),
        "disabled": not enabled(Feature.EVIDENCE_LINKING),
        **{state.value: counts.get(state, 0) for state in State},
        "recent": list(items.filter(generation=F("automation__generation")).order_by("-updated_at", "-pk").values("id", "state")[:20]),
    }


@transaction.atomic
def set_enabled(proceeding, actor, value):
    if value and not enabled(Feature.EVIDENCE_LINKING):
        raise AnalysisError("Evidence matching is disabled on this installation.", 503, "feature_disabled")
    if not actor.is_active:
        raise AnalysisError("Automation unavailable.", 404, "automation_unavailable")
    record, _ = LinkAutomation.objects.select_for_update(no_key=True).get_or_create(proceeding=proceeding, actor=actor)
    if record.enabled != value:
        record.enabled = value
        record.generation += 1
        record.recovery_since = timezone.now() if value else None
        record.recovery_cursor = None
        record.save(update_fields=["enabled", "generation", "recovery_since", "recovery_cursor"])
        record.work_items.filter(state__in=ACTIVE).update(
            state=State.CANCELLED, reason="settings_changed", lease_until=None, updated_at=timezone.now(),
        )
    return settings_payload(proceeding, actor)


def _queue(config, *, request_key=None, **selector):
    if not _available(config):
        return
    request_key = request_key or sha256(str(sorted(selector.items())).encode()).hexdigest()
    item, created = LinkWorkItem.objects.get_or_create(
        automation=config, generation=config.generation, request_key=request_key, defaults=selector,
    )
    if created:
        _enqueue(item.pk)
    return created


def _reading_key(config, reading, *, acquisition_id=None, lock=False):
    """Bind work to this case's currently approved grants for the current reading."""
    version = reading.version
    latest = _automatic_versions(config.proceeding).filter(evidence_item_id=version.evidence_item_id)
    if (latest.values_list("pk", flat=True).first() != version.pk
            or current_run_ids([version.pk]).get(version.pk) != reading.pk):
        return None
    copies = eligible_copies(config.actor, config.proceeding, version)
    copy_ids = {copy.pk for copy in copies}
    if acquisition_id is not None and acquisition_id not in copy_ids:
        return None
    grants = scope.approved_grants(config.proceeding).filter(
        acquisition_id__in=copy_ids, purpose=UseGrant.Purpose.LITIGATION,
    ).order_by("pk")
    if lock:
        grants = grants.select_for_update(of=("self",), nowait=True)
    stamps = [
        (pk, reviewed_at.isoformat() if reviewed_at else None)
        for pk, reviewed_at in grants.values_list("pk", "reviewed_at")
    ]
    if not stamps:
        return None
    return sha256(repr(("review-v2", reading.pk, stamps)).encode()).hexdigest()


def _queue_reading(config, reading, *, acquisition_id=None):
    key = _reading_key(config, reading, acquisition_id=acquisition_id)
    if key:
        _queue(config, request_key=key, reading_id=reading.pk)


def grant_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    """An approved litigation grant may arrive after extraction has finished."""
    if (raw or instance.status != UseGrant.Status.APPROVED or instance.purpose != UseGrant.Purpose.LITIGATION
            or (update_fields is not None and "status" not in update_fields)
            or not enabled(Feature.EVIDENCE_LINKING)):
        return
    configs = list(LinkAutomation.objects.filter(
        proceeding_id=instance.proceeding_id, proceeding__trashed_at__isnull=True, enabled=True, actor__is_active=True,
    ).select_related("actor", "proceeding"))
    if not configs:
        return
    acquisition = instance.acquisition
    version = _automatic_versions(configs[0].proceeding).filter(evidence_item_id=acquisition.evidence_item_id).first()
    if not version or version.blob_id != acquisition.blob_id:
        return
    ids = current_run_ids([version.pk])
    reading = ExtractionRun.objects.filter(pk=ids.get(version.pk)).select_related("version__evidence_item").first()
    if reading is not None:
        for config in configs:
            _queue_reading(config, reading, acquisition_id=acquisition.pk)


def reading_finished(sender, instance, raw=False, **kwargs):
    if raw or instance.status != ExtractionRun.Status.READY or not enabled(Feature.EVIDENCE_LINKING):
        return
    configs = LinkAutomation.objects.filter(
        enabled=True, proceeding__trashed_at__isnull=True, actor__is_active=True,
        proceeding__grants__status=UseGrant.Status.APPROVED, proceeding__grants__purpose=UseGrant.Purpose.LITIGATION,
        proceeding__grants__acquisition__evidence_item_id=instance.version.evidence_item_id,
        proceeding__grants__acquisition__blob_id=instance.version.blob_id,
    ).select_related("actor", "proceeding").distinct()
    for config in configs:
        _queue_reading(config, instance)


def target_changed(sender, instance, raw=False, **kwargs):
    if raw or not enabled(Feature.EVIDENCE_LINKING):
        return
    model = sender._meta.model_name
    if model == "elementproposition":
        selector = Q(pk=instance.pk)
    elif model == "factualproposition":
        selector = Q(proposition_id=instance.pk)
    elif model in ("propositionposition", "paragraphfactlink"):
        selector = Q(proposition_id=instance.proposition_id)
    elif model == "claimissue":
        selector = Q(claim_id=instance.pk)
    elif model == "responsematch":
        selector = Q(claim__register_paragraph_links__paragraph_id=instance.source_paragraph_id)
        if instance.target_claim_id:
            selector |= Q(claim_id=instance.target_claim_id)
    elif model == "paragraphanchor":
        from .link_target_changes import register_paragraph_targets

        selector = register_paragraph_targets(
            instance.pk, instance.family_version.family.proceeding_id, instance.pleading_paragraph_id,
        )
    elif model == "documentfamilyversion":
        selector = Q(claim__register_paragraph_links__paragraph__family_version__family_id=instance.family_id) | Q(
            proposition__register_paragraph_links__paragraph__family_version__family_id=instance.family_id
        )
    else:
        selector = Q(claim_id=instance.claim_id)
    queue_targets(selector)


def queue_targets(selector):
    if not enabled(Feature.EVIDENCE_LINKING):
        return
    links = ElementProposition.objects.filter(
        selector, claim__proceeding__link_automation__enabled=True, claim__proceeding__trashed_at__isnull=True,
    ).select_related("claim__proceeding", "proposition").distinct()
    for link in links:
        configs = link.claim.proceeding.link_automation.filter(
            enabled=True, actor__is_active=True,
        ).select_related("actor", "proceeding")
        target = read_claim_targets(
            link.claim.proceeding, claim_local_id=link.claim.local_id, proposition_local_id=link.proposition.local_id,
        )
        if target:
            for config in configs:
                _queue(config, target_id=link.pk, target_digest=target["digest"])


def _locked(pk):
    config_id = LinkWorkItem.objects.filter(pk=pk).values_list("automation_id", flat=True).first()
    if config_id is None:
        return None, None
    config = LinkAutomation.objects.select_for_update(of=("self",), no_key=True).select_related("actor", "proceeding").filter(
        pk=config_id,
    ).first()
    return config, LinkWorkItem.objects.select_for_update().filter(pk=pk).first()


def _state(item, state, reason="", **fields):
    values = {"state": state, "reason": reason, "lease_until": None, **fields}
    for key, value in values.items():
        setattr(item, key, value)
    item.save(update_fields=[*values, "updated_at"])


def _fenced(config, item, lease):
    return (
        item and item.state == State.RUNNING and item.lease_until == lease and lease > timezone.now()
        and item.generation == config.generation and _available(config)
    )


def run_payload(proceeding, actor, pk):
    row = _visible_work(proceeding, actor).filter(pk=pk).values("id", "state", "reason", "updated_at").first()
    if row is None:
        raise Http404("Work unavailable.")
    return row


@transaction.atomic
def cancel(proceeding, actor, pk):
    if not _visible_work(proceeding, actor).filter(pk=pk).exists():
        raise Http404("Work unavailable.")
    _, item = _locked(pk)
    if item is None or not _visible_work(proceeding, actor).filter(pk=pk).exists():
        raise Http404("Work unavailable.")
    if item.state in ACTIVE:
        _state(item, State.CANCELLED, "user_cancelled")
    return {"id": item.pk, "state": item.state}


@transaction.atomic
def retry(proceeding, actor, pk):
    if not _visible_work(proceeding, actor).filter(pk=pk).exists():
        raise Http404("Work unavailable.")
    config, item = _locked(pk)
    if not item or not _visible_work(proceeding, actor).filter(pk=pk).exists():
        raise Http404("Work unavailable.")
    if item.state != State.FAILED or not _available(config) or item.generation != config.generation:
        raise AnalysisError("This search cannot be retried. Refresh matching settings.", 409)
    if item.reading_id:
        current = _reading_key(config, item.reading) == item.request_key
    else:
        target = read_claim_targets(proceeding, claim_local_id=item.target.claim.local_id,
                                    proposition_local_id=item.target.proposition.local_id)
        current = target and target["digest"] == item.target_digest
    if not current:
        raise Http404("Work unavailable.")
    _state(item, State.QUEUED, attempts=0)
    _enqueue(pk)
    return {"id": item.pk, "state": item.state}


def _next_pair(item, proceeding):
    """Return the next eligible selector pair, revisiting a pair with blocks left."""
    cursor = {"pk__gte" if item.block_cursor is not None else "pk__gt": item.cursor}
    if item.reading_id:
        reading = item.reading
        current_versions = _automatic_versions(proceeding)
        if (not current_versions.filter(evidence_item_id=reading.version.evidence_item_id)
                .values_list("pk", flat=True).first() == reading.version_id
                or current_run_ids([reading.version_id]).get(reading.version_id) != reading.pk):
            raise AnalysisError("Reading unavailable.", 404, "reading_unavailable")
        link = ElementProposition.objects.filter(
            claim__proceeding=proceeding, proposition__proceeding=proceeding, **cursor,
        ).select_related("claim", "proposition").order_by("pk").first()
        return (link.pk, link, reading.pk) if link else None
    link = item.target
    eligible_ids = _automatic_versions(proceeding).values("pk")
    id_cursor = {"version_id__gte" if item.block_cursor is not None else "version_id__gt": item.cursor}
    reading = ExtractionRun.readings().filter(
        version_id__in=eligible_ids, status=ExtractionRun.Status.READY, **id_cursor,
    ).order_by("version_id", "-generation").first()
    return (reading.version_id, link, reading.pk) if reading else None


@transaction.atomic
def _acquire(pk):
    config, item = _locked(pk)
    if not item or item.state != State.QUEUED:
        return None
    if not _available(config) or item.generation != config.generation:
        _state(item, State.CANCELLED, "automation_unavailable")
        return None
    lease = timezone.now() + LEASE
    _state(item, State.RUNNING, attempts=item.attempts + 1, lease_until=lease)
    return config, item, lease


@transaction.atomic
def _finish(pk, lease, state, reason="", **progress):
    config, item = _locked(pk)
    if not _fenced(config, item, lease):
        return
    _state(item, state, reason, **progress)
    if state == State.QUEUED:
        _enqueue(item.pk)


def execute(pk):
    acquired = _acquire(pk)
    if acquired is None:
        return
    config, item, lease = acquired

    def guard():
        latest_config, latest_item = _locked(pk)
        if not _fenced(latest_config, latest_item, lease):
            raise LeaseLost()
        # Match proposal publication's proceeding-before-grant lock order.
        Proceeding.objects.select_for_update(no_key=True).get(pk=latest_config.proceeding_id)
        if _reading_key(latest_config, reading, lock=True) != reading_key:
            raise AnalysisError("Reading access changed.", 409, "reading_changed")

    try:
        timeline_phase = item.reading_id and item.cursor == TIMELINE_CURSOR
        pair = None if timeline_phase else _next_pair(item, config.proceeding)
        if pair is None and not item.reading_id:
            _finish(pk, lease, State.COMPLETE)
            return
        run_id = pair[2] if pair else item.reading_id
        reading = ExtractionRun.objects.select_related("version__evidence_item").filter(pk=run_id).first()
        reading_key = _reading_key(config, reading) if reading else None
        if not reading_key:
            raise AnalysisError("Reading access changed.", 409, "reading_changed")
        if item.reading_id and item.request_key != reading_key:
            _queue(config, request_key=reading_key, reading_id=run_id)
            raise AnalysisError("Reading access changed.", 409, "reading_changed")
        if pair is None:
            next_block = timeline_discovery.discover(
                config.actor, config.proceeding, reading,
                after_block=item.block_cursor if timeline_phase else None,
                publication_guard=guard,
            )
            if next_block is None:
                _finish(pk, lease, State.COMPLETE, block_cursor=None)
            else:
                _finish(pk, lease, State.QUEUED, cursor=TIMELINE_CURSOR, block_cursor=next_block, attempts=0)
            return
        pair_id, target, _ = pair
        next_block = None
        try:
            result = find_evidence(
                config.actor, config.proceeding, claim_local_id=target.claim.local_id,
                proposition_local_id=target.proposition.local_id, reading_run_id=run_id,
                target_digest=item.target_digest or None, publication_guard=guard,
                after_block=item.block_cursor if pair_id == item.cursor else None,
            )
            next_block = result["next_block"]
        except AnalysisError as error:
            if error.code not in ("target_unavailable", "reading_unavailable"):
                raise
            if (item.target_id and error.code == "target_unavailable"
                    or item.reading_id and error.code == "reading_unavailable"):
                raise
        _finish(pk, lease, State.QUEUED, cursor=pair_id, block_cursor=next_block, attempts=0)
    except LeaseLost:
        return
    except AnalysisError as error:
        _finish(pk, lease, State.CANCELLED if error.status in (404, 409) else State.FAILED, error.code)
    except Exception:
        if item.attempts >= MAX_ATTEMPTS:
            _finish(pk, lease, State.FAILED, "worker_error")
        else:
            _finish(pk, lease, State.QUEUED, "retrying")
        raise


def reconcile():
    """Requeue broker misses and expired leases from the installation's durable queue."""
    now = timezone.now()
    candidates = LinkWorkItem.objects.filter(
        Q(state=State.QUEUED)
        | Q(state=State.RUNNING, lease_until__lte=now)
        | Q(state=State.RUNNING, lease_until__isnull=True),
    ).order_by("updated_at", "pk").values_list("pk", flat=True)[:RECONCILE_BATCH]
    for pk in list(candidates):
        with transaction.atomic():
            config, item = _locked(pk)
            if not item or item.state not in ACTIVE or (item.lease_until and item.lease_until > now):
                continue
            if not _available(config) or item.generation != config.generation:
                _state(item, State.CANCELLED, "automation_unavailable")
            elif item.attempts >= MAX_ATTEMPTS:
                _state(item, State.FAILED, "worker_timeout")
            else:
                _state(item, State.QUEUED)
                _enqueue(pk)


    from .link_backfill import recover_missed_readings

    recover_missed_readings()
