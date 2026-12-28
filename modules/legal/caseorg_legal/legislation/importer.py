"""Write parsed instruments to the database, idempotently, and run a whole import.

- Instruments are matched by (jurisdiction, kind, code), sections by (instrument, label); both are
  updated in place so notes and uses keep pointing at the same rows.
- Unchanged sections are not written. Changed or new sections get a fresh search vector.
- A section missing from the new text is deleted, unless a proceeding has pinned it
  or written a note on it: then it is kept as an earlier copy, so the use stays valid.
- Instruments missing from a completed import are removed the same way.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.contrib.postgres.search import SearchVector
from django.db import connection, transaction
from django.utils import timezone

from . import fetch
from .models import LICENCE_NOTE, Instrument, Jurisdiction, LegislationSource, Section, SectionNote, SectionUse
from .parser import ParsedInstrument, ParseError, parse_instrument

log = logging.getLogger(__name__)

# Rough totals for progress while the stream is read (no member count is known up front).
EXPECTED = {"act": 980, "regulation": 4950}
STALE_AFTER = timedelta(minutes=30)  # an active import with no progress for this long has died
JOB_TIMEOUT_S = 3 * 3600
SECTION_FIELDS = ("heading", "path", "text", "text_sha", "order", "anchor", "repealed", "missing_from_source")


def official_url(kind: str, code: str) -> str:
    folder = "acts" if kind == Instrument.Kind.ACT else "regulations"
    return f"https://laws-lois.justice.gc.ca/eng/{folder}/{code}/"


def search_vector():
    return SearchVector("heading", weight="A", config="english") + SearchVector("text", weight="B", config="english")


def save_instrument(parsed: ParsedInstrument, sha: str) -> dict:
    """Upsert one federal instrument and its sections. Returns {created, updated, deleted, kept} section counts."""
    stats, _ = upsert_instrument(parsed, jurisdiction=Jurisdiction.CANADA, defaults={
        "short_title": parsed.short_title, "long_title": parsed.long_title, "citation": parsed.citation,
        "in_force_start": parsed.in_force_start, "last_amended": parsed.last_amended,
        "repealed": parsed.repealed, "source_sha": sha, "official_url": official_url(parsed.kind, parsed.code),
        "source": Instrument.Source.JUSTICE_XML, "source_ref": parsed.code, "currency_date": parsed.in_force_start,
        "fetched_at": timezone.now(), "licence_note": LICENCE_NOTE, "structured": True,
    })
    return stats


def upsert_instrument(parsed: ParsedInstrument, *, jurisdiction: str, defaults: dict) -> tuple[dict, Instrument]:
    """Upsert one instrument by (jurisdiction, kind, code) and its sections by label, in place.

    Returns ({created, updated, deleted, kept} section counts, the instrument).
    """
    stats = {"created": 0, "updated": 0, "deleted": 0, "kept": 0}
    with transaction.atomic():
        inst, _ = Instrument.objects.update_or_create(
            jurisdiction=jurisdiction, kind=parsed.kind, code=parsed.code, defaults=defaults,
        )
        existing = {s.label: s for s in Section.objects.filter(instrument=inst).defer("search")}
        new, changed, touched = [], [], []
        seen = set()
        for p in parsed.sections:
            seen.add(p.label)
            values = {key: getattr(p, key) for key in SECTION_FIELDS}
            row = existing.get(p.label)
            if row is None:
                new.append(Section(instrument=inst, label=p.label, **values))
                continue
            if all(getattr(row, k) == v for k, v in values.items()):
                continue
            text_changed = row.text_sha != p.text_sha or row.heading != p.heading
            for k, v in values.items():
                setattr(row, k, v)
            changed.append(row)
            if text_changed:
                touched.append(row.id)
        gone = [s for label, s in existing.items() if label not in seen]
        if gone:
            pinned = set(SectionUse.objects.filter(section__in=gone).values_list("section_id", flat=True))
            pinned |= set(SectionNote.objects.filter(section__in=gone).values_list("section_id", flat=True))
            drop = [s.id for s in gone if s.id not in pinned]
            if drop:
                Section.objects.filter(id__in=drop).delete()
            keep = [s for s in gone if s.id in pinned and not s.missing_from_source]
            for s in keep:
                s.missing_from_source = True
                s.repealed = True  # keep the old inactive marker for older replicas
            if keep:
                Section.objects.bulk_update(keep, ["repealed", "missing_from_source"])
            stats["deleted"] += len(drop)
            stats["kept"] += len(pinned)
        if changed:
            Section.objects.bulk_update(changed, list(SECTION_FIELDS), batch_size=500)
        if new:
            created = Section.objects.bulk_create(new, batch_size=500)
            touched.extend(s.id for s in created)
        if touched:
            Section.objects.filter(id__in=touched).update(search=search_vector())
        stats["created"] += len(new)
        stats["updated"] += len(changed)
    return stats, inst


def remove_missing(kinds: set[str], seen: dict[str, set[str]]) -> int:
    """Delete instruments of `kinds` the finished import did not contain (unless pinned or noted in a case)."""
    removed = 0
    for kind in kinds:
        qs = Instrument.objects.filter(jurisdiction=Jurisdiction.CANADA, kind=kind).exclude(
            code__in=seen.get(kind, set())
        )
        for inst in qs:
            if (SectionUse.objects.filter(section__instrument=inst).exists()
                    or SectionNote.objects.filter(section__instrument=inst).exists()):
                # A complete archive may also omit an entire pinned law.
                inst.sections.filter(missing_from_source=False).update(missing_from_source=True, repealed=True)
                continue
            inst.delete()
            removed += 1
    return removed


def counts() -> dict:
    """Federal counts (the bulk import's own state); provincial laws are imported one by one."""
    federal = Instrument.objects.filter(jurisdiction=Jurisdiction.CANADA)
    return {
        "acts": federal.filter(kind=Instrument.Kind.ACT).count(),
        "regulations": federal.filter(kind=Instrument.Kind.REGULATION).count(),
        "sections": Section.objects.filter(instrument__jurisdiction=Jurisdiction.CANADA).count(),
    }


# ------------------------------------------------------------------ queueing and the job


class ImportBusy(Exception):
    pass


def active_import() -> LegislationSource | None:
    """The import in progress, if any; one that stopped updating long ago is marked failed."""
    row = LegislationSource.objects.filter(status__in=LegislationSource.ACTIVE).order_by("-id").first()
    if row is not None and row.updated_at < timezone.now() - STALE_AFTER:
        LegislationSource.objects.filter(id=row.id).update(
            status=LegislationSource.Status.FAILED, message="The import stopped unexpectedly. Try again.",
            updated_at=timezone.now(),
        )
        return active_import()
    return row


def queue_import(*, user, include_regulations: bool) -> LegislationSource:
    """Create a queued import and enqueue the job after commit. ImportBusy if one is running."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [7_413_201])  # one queuer at a time
        if active_import() is not None:
            raise ImportBusy()
        row = LegislationSource.objects.create(
            imported_by=user, include_regulations=include_regulations, status=LegislationSource.Status.QUEUED,
            message="Waiting for the background worker…",
        )
        transaction.on_commit(lambda: _enqueue(row.id))
    return row


def _enqueue(source_id: int) -> None:
    from django_q.tasks import async_task

    async_task("caseorg_legal.legislation.importer.run_import", source_id, task_name=f"legislation-{source_id}-{int(time.time())}",
               timeout=JOB_TIMEOUT_S)


def _set(source_id: int, **fields) -> None:
    fields["updated_at"] = timezone.now()
    LegislationSource.objects.filter(id=source_id).update(**fields)


def run_import(source_id: int) -> None:
    """The background job. Claims the queued row once (a redelivered task does nothing)."""
    claimed = LegislationSource.objects.filter(id=source_id, status=LegislationSource.Status.QUEUED).update(
        status=LegislationSource.Status.DOWNLOADING, progress=0, message="Checking the latest version…",
        updated_at=timezone.now(),
    )
    if not claimed:
        log.info("legislation: import %s already claimed or finished; skipping", source_id)
        return
    source = LegislationSource.objects.get(id=source_id)
    started = time.monotonic()
    try:
        _run(source)
    except Exception as exc:  # noqa: BLE001 - every failure ends the import with a message
        log.exception("legislation: import %s failed", source_id)
        message = str(exc) if isinstance(exc, fetch.FetchError) else f"The import failed: {exc.__class__.__name__}."
        _set(source_id, status=LegislationSource.Status.FAILED, message=message[:500])
        return
    log.info("legislation: import %s finished in %.0fs", source_id, time.monotonic() - started)


def _run(source: LegislationSource) -> None:
    user = source.imported_by
    sha = fetch.latest_sha(user=user)
    _set(source.id, commit_sha=sha, message="Downloading from GitHub…")
    kinds = {"act", "regulation"} if source.include_regulations else {"act"}
    expected = sum(EXPECTED[k] for k in kinds)
    seen: dict[str, set[str]] = {k: set() for k in kinds}
    totals = {"created": 0, "updated": 0, "deleted": 0, "kept": 0, "failed": 0}
    failures: list[str] = []
    stats = fetch.TarStats()
    done = 0
    last_tick = 0.0
    with fetch.open_tarball(sha, user=user) as stream:
        for kind, code, data in fetch.iter_xml(stream, include_regulations=source.include_regulations, stats=stats):
            if done == 0:
                _set(source.id, status=LegislationSource.Status.PARSING, message="Reading Acts…")
            try:
                parsed = parse_instrument(data, kind=kind, code=code)
            except ParseError as exc:
                totals["failed"] += 1
                failures.append(code)
                log.warning("legislation: %s", exc)
                continue
            finally:
                del data
            for k, v in save_instrument(parsed, sha).items():
                totals[k] += v
            seen[kind].add(code)
            done += 1
            now = time.monotonic()
            if now - last_tick > 2:
                last_tick = now
                label = "Acts" if kind == "act" else "Regulations"
                _set(source.id, progress=min(95, done * 95 // max(expected, 1)),
                     message=f"Reading {label}… {done} instruments")
    if done == 0:
        raise fetch.FetchError("The download held no legislation files.")
    # A skipped file or absent folder is not evidence that the publisher removed
    # the law. Keep the previous copies until a complete import can replace them.
    incomplete = bool(failures or stats.rejected or any(not seen[kind] for kind in kinds))
    removed = 0 if incomplete else remove_missing(kinds, seen)
    result = counts()
    result.update({
        "read": done, "sections_created": totals["created"], "sections_updated": totals["updated"],
        "sections_deleted": totals["deleted"], "sections_kept_pinned": totals["kept"], "instruments_removed": removed,
        "parse_failures": failures[:50], "rejected_members": stats.rejected[:50], "incomplete": incomplete,
    })
    message = f"Ready: {result['acts']} Acts, {result['regulations']} Regulations."
    if incomplete:
        message = ("Import incomplete. Some laws may be missing or out of date. "
                   "Previous copies of unread laws were kept. Try the download again.")
    _set(source.id, status=LegislationSource.Status.READY, progress=100, counts=result, imported_at=timezone.now(),
         message=message)
