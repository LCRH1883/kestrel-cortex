"""Prepare-presentation jobs: validate a request, queue it, freeze it in the worker.

``create`` checks everything the client sent (kind/audience combination, scope visible here → generic 404,
FROZEN binder edition of this proceeding, date range, formats: kept to those the kind produces, so the stored
request, which the detail returns, lists only files that can exist), stores a queued ``GraphSnapshot`` (EX1…) and
enqueues ``freeze`` with django-q2 after the transaction commits. ``freeze`` builds the audience-cleared data
(``snapshots.build``), renders the files (``export_render.render``; until it exists only ``snapshot.json``),
stores them with their hashes and a manifest, and marks the snapshot ready. Data and files never change after
that: a re-export is a new EX id.
"""

from __future__ import annotations

import logging
import time

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.cases.models import Proceeding

from ..models import GraphSnapshot, GraphSnapshotFile
from . import reports, snapshots
from .common import AnalysisError

log = logging.getLogger(__name__)

MANIFEST_FORMAT = "case-organizer.analysis-export-manifest/1"
FORMATS = ("pdf", "html", "svg", "json", "zip")
JOB_TIMEOUT_S = 600
MAX_TITLE = 300


FORMAT_NAMES = {"pdf": "PDF", "html": "HTML", "svg": "SVG", "json": "JSON", "zip": "ZIP"}


def kind_formats(kind: str) -> list[str]:
    """The formats ``kind`` actually produces (only relationship diagrams and proof charts have SVG files)."""
    from .export_render import formats_for

    return list(formats_for(kind))


def _formats(value, kind: str) -> list[str]:
    """The requested formats, kept to those this kind produces, in a fixed order. Nothing asked → all of them."""
    produced = kind_formats(kind)
    if value in (None, []):
        return produced
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AnalysisError("Choose the file formats from the list.")
    unknown = [v for v in value if v not in FORMATS]
    if unknown:
        raise AnalysisError("Choose the file formats from the list.")
    chosen = [f for f in produced if f in value]
    if not chosen:
        names = ", ".join(FORMAT_NAMES[f] for f in produced)
        raise AnalysisError(f"This kind of export has no file in the chosen format. Choose from {names}.")
    return chosen


def clean_request(proceeding: Proceeding, user, raw) -> tuple[dict, object]:
    """The request as stored, and the binder edition. Raises AnalysisError (400 / generic 404)."""
    if not isinstance(raw, dict):
        raise AnalysisError("Send the export request as an object.")
    kind = raw.get("kind")
    if reports.is_report(kind):  # Reports (Word, Excel): event filters and options instead of a scope
        return reports.clean_request(proceeding, user, raw), None
    if kind not in snapshots.BUILDERS:
        raise AnalysisError("Choose what to export.")
    audience = raw.get("audience")
    if audience not in ("private", "shareable"):
        raise AnalysisError("Choose who the export is for.")
    if audience == "shareable" and kind in snapshots.PRIVATE_ONLY:
        raise AnalysisError("This kind of export is private work product and cannot be prepared for sharing.")
    scope_in = raw.get("scope") if isinstance(raw.get("scope"), dict) else None
    if scope_in is None:
        raise AnalysisError("Choose what the export covers.")
    scope = snapshots.resolve_scope(proceeding, user, kind, scope_in, audience=audience)
    compare = raw.get("compare") or []
    if compare:
        if kind != "relationship":
            raise AnalysisError("Comparing cases is only available for relationship diagrams.")
        if not isinstance(compare, list) or not all(isinstance(c, str) for c in compare):
            raise AnalysisError("List the compared cases by code.")
        found = set(Proceeding.objects.filter(code__in=compare).values_list("code", flat=True))
        if set(compare) - found:
            raise snapshots.not_found()
        compare = [c for c in dict.fromkeys(compare) if c != proceeding.code]
    date_from = snapshots.parse_date(raw.get("date_from"), "start")
    date_to = snapshots.parse_date(raw.get("date_to"), "end")
    if date_from and date_to and date_from > date_to:
        raise AnalysisError("The start date must not be after the end date.")
    edition = None
    edition_id = raw.get("binder_edition_id")
    if edition_id not in (None, ""):
        from caseorg_legal.binders.models import BinderEdition

        try:
            edition_id = int(edition_id)
        except (TypeError, ValueError):
            raise snapshots.not_found() from None
        edition = BinderEdition.objects.select_related("binder").filter(
            id=edition_id, binder__proceeding=proceeding
        ).first()
        if edition is None:
            raise snapshots.not_found()
        if not edition.is_frozen:
            raise AnalysisError("Choose a frozen binder edition: only a frozen edition has fixed paper locations.")
    title = raw.get("title") or ""
    if not isinstance(title, str):
        raise AnalysisError("The title must be text.")
    title = " ".join(title.split())
    if len(title) > MAX_TITLE:
        raise AnalysisError(f"Keep the title under {MAX_TITLE} characters.")
    request = {
        "kind": kind,
        "audience": audience,
        "title": title or snapshots.default_title(kind, scope),
        # The checked scope; a saved view and an argument are stored by id, claims and incidents by local id.
        "scope": {"kind": scope.kind, **({"id": scope.id} if scope.id is not None else {})},
        "compare": compare,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "binder_edition_id": edition.id if edition else None,
        # Only the formats this kind produces (a chronology has no SVG); the detail returns this request.
        "formats": _formats(raw.get("formats"), kind),
    }
    return request, edition


def _next_export_id(proceeding: Proceeding, existing: list[str]) -> str:
    """EX ids are printed on files that leave the app, so a deleted export's id is never handed out again
    (unlike other analysis ids, which reuse a freed highest number on the hub)."""
    from caseorg_core.sync.labels import NoLabelBlock, analysis_series, next_number, next_provisional_label

    highest = max((int(v[2:]) for v in existing if v.startswith("EX") and v[2:].isdigit()), default=0)
    series = analysis_series(proceeding, "EX")
    try:
        return f"EX{next_number(series, floor=highest + 1, reuse=False)}"
    except NoLabelBlock:
        taken = set(existing)
        while True:
            candidate = next_provisional_label("EX", series, tag_len=4)
            if candidate not in taken:
                return candidate


def create(proceeding: Proceeding, user, raw) -> GraphSnapshot:
    request, edition = clean_request(proceeding, user, raw)
    with transaction.atomic():
        Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
        existing = list(GraphSnapshot.objects.filter(proceeding=proceeding).values_list("local_id", flat=True))
        snap = GraphSnapshot.objects.create(
            proceeding=proceeding,
            local_id=_next_export_id(proceeding, existing),
            title=request["title"],
            kind=request["kind"],
            audience=request["audience"],
            request=request,
            binder_edition=edition,
            created_by=user,
        )
        snap_id = snap.id
        transaction.on_commit(lambda: enqueue(snap_id))
    return snap


def enqueue(snapshot_id: int) -> None:
    from django_q.tasks import async_task

    async_task("caseorg_legal.analysis.services.export_jobs.freeze", snapshot_id,
               task_name=f"export-{snapshot_id}-{int(time.time())}", timeout=JOB_TIMEOUT_S)


# ------------------------------------------------------------------ worker task


def _render(data: dict, formats: list[str]) -> list[tuple[str, str, bytes]]:
    try:
        from .export_render import render
    except ImportError:
        return [("snapshot.json", "application/json", snapshots.canonical(data))]
    return list(render(data, formats))


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _select(files, formats: list[str]) -> list[tuple[str, str, bytes]]:
    chosen = [f for f in files if _ext(f[0]) in formats]
    return chosen or list(files)


def manifest_for(files: list[tuple[str, str, bytes]]) -> dict:
    return {
        "format": MANIFEST_FORMAT,
        "files": [
            {"name": name, "sha256": snapshots.sha256(content), "size": len(content)}
            for name, _mt, content in sorted(files, key=lambda f: f[0])
        ],
    }


AUDIT_EXPORT_READY = "export.analysis_frozen"  # plain words registered in analysis/apps.py


def freeze(snapshot_id: int) -> None:
    """Build, render and store one queued snapshot. Ready snapshots are never touched again."""
    claimed = GraphSnapshot.objects.filter(
        id=snapshot_id, status__in=[GraphSnapshot.Status.QUEUED, GraphSnapshot.Status.BUILDING]
    ).update(status=GraphSnapshot.Status.BUILDING)
    if not claimed:
        return
    snap = GraphSnapshot.objects.select_related("proceeding", "created_by").get(id=snapshot_id)
    frozen_at = timezone.now().replace(microsecond=0)
    try:
        if reports.is_report(snap.kind):
            from .report_render import render as render_report

            data, omitted, documents = reports.collect(snap.proceeding, snap.created_by, snap.request,
                                                       frozen_at=frozen_at)
            files = render_report(data, snap.request.get("formats") or list(reports.REPORT_KINDS[snap.kind]),
                                  documents)
        else:
            data, omitted = snapshots.build(snap.proceeding, snap.created_by, snap.request, frozen_at=frozen_at)
            formats = snap.request.get("formats") or kind_formats(snap.kind)
            files = _select(_render(data, formats), formats)
        names = [f[0] for f in files]
        if len(set(names)) != len(names):
            raise RuntimeError("duplicate file names from the renderer")
        manifest = manifest_for(files)
        with transaction.atomic():
            locked = GraphSnapshot.objects.select_for_update().get(id=snapshot_id)
            if locked.status != GraphSnapshot.Status.BUILDING:
                return
            from .snapshot_clearance import cleared_data

            if not cleared_data(snap.proceeding, snap.created_by, snap.audience, data):
                raise AnalysisError("A source is no longer cleared for this export. Prepare a new export.")
            for name, media_type, content in files:
                GraphSnapshotFile.objects.create(
                    snapshot=locked, name=name, media_type=media_type, content=bytes(content),
                    sha256=snapshots.sha256(content), size=len(content),
                )
            locked.data = data
            locked.data_sha256 = snapshots.sha256(snapshots.canonical(data))
            locked.manifest = manifest
            locked.manifest_sha256 = snapshots.sha256(snapshots.canonical(manifest))
            locked.omitted_count = omitted
            locked.frozen_at = frozen_at
            locked.status = GraphSnapshot.Status.READY
            locked.error = ""
            locked.save()
            audit.record(locked.created_by, AUDIT_EXPORT_READY, target=("analysis export", locked.id, locked.local_id),
                         proceeding=locked.proceeding,
                         detail={"kind": locked.kind, "files": names, "manifest_sha256": locked.manifest_sha256})
    except AnalysisError as exc:
        _fail(snapshot_id, str(exc))
    except Exception:  # noqa: BLE001 - the user sees a plain message; details stay in the log
        log.exception("export %s failed", snapshot_id)
        _fail(snapshot_id, "The export could not be prepared. Try again, or prepare a new export.")


def _fail(snapshot_id: int, message: str) -> None:
    GraphSnapshot.objects.filter(id=snapshot_id).exclude(status=GraphSnapshot.Status.READY).update(
        status=GraphSnapshot.Status.FAILED, error=message
    )
    GraphSnapshotFile.objects.filter(snapshot_id=snapshot_id, snapshot__status=GraphSnapshot.Status.FAILED).delete()
