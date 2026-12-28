"""Confirm one bounded page of permitted evidence with a five-minute preview."""

from hashlib import sha256

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core.citations.services import current_run_ids
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from ..link_models import LinkAutomation
from . import link_jobs
from .common import AnalysisError
from .link_copy_selection import eligible_versions

LIMIT = 20
SALT = "analysis.link-backfill.v1"


def stale():
    return AnalysisError("Matching or access changed. Preview this page again.", 409, "refresh_preview")


@transaction.atomic
def scan(proceeding, actor, data):
    if not isinstance(data, dict) or set(data) not in ({"after"}, {"token"}, {"token", "selected"}):
        raise AnalysisError("Send a preview position or a confirmation token.")
    config = LinkAutomation.objects.select_for_update().filter(proceeding=proceeding, actor=actor).first()
    if not config or not link_jobs._available(config):
        raise stale()
    confirming = "token" in data
    if confirming:
        token = data["token"]
        if not isinstance(token, str) or len(token) > 512:
            raise stale()
        try:
            after, expected = signing.loads(token, salt=SALT, max_age=300)
        except signing.BadSignature:
            raise stale()
    else:
        after = data["after"]
    if type(after) is not int or not 0 <= after < 2**63:
        raise AnalysisError("Invalid preview position.")
    versions = eligible_versions(proceeding).filter(evidence_item__area="", evidence_item_id__gt=after)
    rows = list(policy.readable_versions(actor, proceeding, versions, policy.UI)
                .values_list("evidence_item_id", "pk")[:LIMIT + 1])
    page = rows[:LIMIT]
    runs = current_run_ids([pk for _, pk in page])
    readings = ExtractionRun.objects.select_related("version__evidence_item").in_bulk(runs.values())
    jobs = []
    labels = []
    for _, version in page:
        reading = readings.get(runs.get(version))
        if reading:
            key = link_jobs._reading_key(config, reading)
            if key:
                labels.append(reading.version.evidence_item.label)
                jobs.append((reading.pk, key))
    digest = sha256(repr((actor.pk, proceeding.pk, config.pk, config.generation, rows, jobs, labels)).encode()).hexdigest()
    report = {"ready": len(jobs), "unavailable": len(page) - len(jobs),
              "next": page[-1][0] if len(rows) > LIMIT else None}
    if not confirming:
        return {**report, "labels": labels, "token": signing.dumps([after, digest], salt=SALT)}
    if digest != expected:
        raise stale()
    if "selected" in data:
        selected = data["selected"]
        if (not isinstance(selected, list) or not 0 < len(selected) <= len(jobs)
                or any(type(i) is not int or not 0 <= i < len(jobs) for i in selected)
                or len(set(selected)) != len(selected)):
            raise AnalysisError("Choose one or more readings from this preview.")
        jobs = [jobs[i] for i in selected]
        report["ready"] = len(jobs)
    created = sum(bool(link_jobs._queue(config, request_key=key, reading_id=pk)) for pk, key in jobs)
    return {**report, "created": created}


def recover_missed_readings():
    """Sweep a bounded page per active consent. Never infer consent for pre-existing history."""
    configs = LinkAutomation.objects.filter(
        enabled=True, actor__is_active=True, proceeding__trashed_at__isnull=True,
    ).values_list("pk", flat=True)
    for pk in configs.iterator():
        with transaction.atomic():
            config = (LinkAutomation.objects.select_for_update(skip_locked=True, of=("self",))
                      .select_related("actor", "proceeding").filter(pk=pk).first())
            if not config or not link_jobs._available(config):
                continue
            if config.recovery_since is None:
                # An older installation has no reliable opt-in time.
                config.recovery_since = timezone.now()
                config.save(update_fields=["recovery_since"])
                continue
            allowed = policy.readable_versions(
                config.actor, config.proceeding, link_jobs._automatic_versions(config.proceeding), policy.UI,
            )
            runs = list(ExtractionRun.readings().filter(
                Q(queued_at__gte=config.recovery_since) | Q(finished_at__gte=config.recovery_since),
                pk__gt=config.recovery_cursor or 0, version_id__in=allowed.values("pk"),
                status=ExtractionRun.Status.READY,
            ).select_related("version__evidence_item").order_by("pk")[:LIMIT + 1])
            for reading in runs[:LIMIT]:
                link_jobs._queue_reading(config, reading)
            cursor = runs[LIMIT - 1].pk if len(runs) > LIMIT else None
            if cursor != config.recovery_cursor:
                config.recovery_cursor = cursor
                config.save(update_fields=["recovery_cursor"])
