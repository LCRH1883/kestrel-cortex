"""Files whose newest processing failed or needs a look, in every case, and where each one is used.

A file is named only where the signed-in user may see it: in a case through ``documents.scope``, in a case's Trash, in a
deleted case, or in the Evidence Inbox. Sealed files, and files no case may use any more, are only counted.
The number of queries grows with the number of cases concerned, never with the number of files.
"""

from __future__ import annotations

from collections import Counter
from urllib.parse import quote

from django.db.models import Exists, OuterRef, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun

from . import file_places, scope
from .models import Acquisition, DocumentVersion, EvidenceItem, UseGrant

PROBLEMS = (ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW)
SHOWN = 200


def _runs():
    newest = ExtractionRun.objects.order_by("version_id", "-generation").distinct("version_id")
    return (ExtractionRun.objects.filter(pk__in=newest.values("pk"), status__in=PROBLEMS)
            .select_related("version__evidence_item").order_by("-id"))


def counts() -> dict[tuple[str, str], int]:
    """{(state, step it stopped at): how many files}, naming none."""
    return Counter(_runs().order_by().values_list("status", "failed_step"))


def _case_name(case: Proceeding) -> str:
    return " · ".join(part for part in (case.code, case.label or case.title) if part)


def _copies(acquisitions):
    return Exists(acquisitions.filter(evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id")))


def _ids(ids, acquisitions) -> set[int]:
    return set(DocumentVersion.objects.filter(pk__in=ids).filter(_copies(acquisitions)).values_list("pk", flat=True))


def _in_cases(user, runs) -> dict[int, list[dict]]:
    from caseorg_core.review import policy  # noqa: PLC0415 - review depends on documents

    items = {run.version_id: run.version.evidence_item for run in runs}
    out: dict[int, list[dict]] = {version_id: [] for version_id in items}
    concerned = UseGrant.objects.filter(
        status=UseGrant.Status.APPROVED, acquisition__evidence_item__in={item.pk for item in items.values()})
    for case in Proceeding.all_objects.filter(pk__in=concerned.values("proceeding_id")).order_by("code"):
        name = _case_name(case)
        visible = set(scope.all_visible_versions(case).filter(pk__in=items).values_list("pk", flat=True))
        if case.trashed_at is not None:
            for version_id in visible:
                out[version_id].append({"name": f"Deleted case {name}", "url": None})
            continue
        used = file_places.places(user, case, visible)
        # Another case's file can have the same number as one of this case's own, which the address would then open.
        shared = {items[v].label for v in visible if items[v].proceeding_id != case.pk}
        taken = set(EvidenceItem.objects.filter(proceeding=case, label__in=shared).values_list("label", flat=True)) \
            if shared else set()
        for version_id in visible:
            item = items[version_id]
            opens = item.proceeding_id == case.pk or item.label not in taken
            out[version_id].append({"name": f"{item.label} in {name}", "url":
                                    f"/c/{case.code}/evidence/{quote(item.label, safe='')}" if opens else None})
            out[version_id] += used.get(version_id, [])
        thrown = {version_id for version_id, item in items.items() if item.trashed_at is not None}
        if thrown:
            kept = policy.granted_acquisitions(case).filter(policy.not_sealed_acquisitions(case))
            for version_id in _ids(thrown, kept):
                out[version_id].append({"name": f"Trash of {name}", "url": f"/c/{case.code}/evidence"})
    return out


def in_inbox(ids) -> set[int]:
    """Not filed in any case yet. Sealed ones are left out, as everywhere outside private review."""
    from caseorg_core.review import policy  # noqa: PLC0415
    from caseorg_core.review.models import Restriction  # noqa: PLC0415

    sealed = policy.active_restrictions().filter(category=Restriction.Category.SEALED)
    waiting = Acquisition.objects.filter(grants__isnull=True, evidence_item__trashed_at__isnull=True).exclude(
        Q(Exists(sealed.filter(acquisition=OuterRef("pk")))) | Q(Exists(sealed.filter(item=OuterRef("evidence_item")))))
    return _ids(ids, waiting)


def places(user, runs) -> dict[int, list[dict]]:
    """{version id: where this person may see it}, empty for a file that may not be named. ``runs`` is anything with
    ``version_id`` and ``version``."""
    found = _in_cases(user, runs)
    for version_id in in_inbox([version_id for version_id, where in found.items() if not where]):
        found[version_id].append({"name": "Evidence Inbox", "url": "/inbox"})
    return found


def listing(user) -> dict:
    """{"files": [...newest first], "total": every such file, "hidden": how many of the newest cannot be named}."""
    runs = list(_runs()[:SHOWN])
    total = len(runs) if len(runs) < SHOWN else _runs().count()
    where = places(user, runs)
    files = [{
        "id": run.version_id,
        "label": run.version.evidence_item.label,
        "title": run.version.evidence_item.title,
        "version": run.version.number,
        "status": run.status,
        "status_label": run.get_status_display(),
        "failed_step": run.failed_step,
        "error": run.error,
        "where": where[run.version_id],
    } for run in runs if where[run.version_id]]
    return {"files": files, "total": total, "hidden": len(runs) - len(files)}
