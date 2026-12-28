"""Background check for suggested common origins, one case at a time, in short batches.

``tick`` runs on a schedule and queues ``scan_case`` for each case with readings not yet compared. A batch compares a
few versions with the rest of the case, stores positions of shared text (``OriginMatch``) and queues itself again
while work is left. Only versions the case may see now are read or compared; the result is filtered again by
``origin_matches`` on every request, because a grant can change afterwards. It decides nothing and never touches a
person's ``SourceOriginGroup`` reviews.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from django.db import connection, transaction
from django.db.models import Q
from django_q.tasks import async_task

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run_ids
from caseorg_core.correspondence.models import ConversationLink, CorrespondenceParticipant, EmailMessage
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun

from ..origin_models import OriginCheck, OriginMatch, OriginPrint
from . import origin_compare, origin_quotes
from .origin_reading import KINDS, Reading, load, pieces

log = logging.getLogger(__name__)
TASK = "caseorg_legal.analysis.services.origin_scan.scan_case"
RULE = 1  # raise it to compare everything again after changing how items are compared
BATCH = 25
BATCH_SECONDS = 45
MAX_CANDIDATES = 24
MIN_ESTIMATE = 0.25
SPREAD = 4  # other documents using the same wording inside their own text
LOCK_SPACE = 0x0C0A


def newest(proceeding) -> list[DocumentVersion]:
    """The newest visible version of each item that can be compared. Identical bytes count once already, so one
    item stands for them all: the evidence item before a court document or a letter."""
    rows = (scope.all_visible_versions(proceeding).select_related("evidence_item")
            .order_by("evidence_item_id", "-number").distinct("evidence_item_id"))
    by_blob: dict[int, DocumentVersion] = {}
    for version in rows:
        if version.kind not in KINDS:
            continue
        kept = by_blob.get(version.blob_id)
        if kept is None or (bool(version.evidence_item.area), version.pk) < (bool(kept.evidence_item.area), kept.pk):
            by_blob[version.blob_id] = version
    return sorted(by_blob.values(), key=lambda v: v.pk)


def pending(proceeding) -> tuple[list[tuple[DocumentVersion, int]], int, int]:
    """((version, reading id) still to compare, readable items, items that could not be compared)."""
    versions = newest(proceeding)
    runs = current_run_ids([v.pk for v in versions])
    done = {v: (r, failed) for v, r, failed in OriginCheck.objects.filter(proceeding=proceeding, rule=RULE)
            .values_list("version_id", "run_id", "failed")}
    ready = [(v, runs[v.pk]) for v in versions if v.pk in runs]
    todo = [(v, run) for v, run in ready if done.get(v.pk, (None,))[0] != run]
    return todo, len(ready), sum(1 for v, run in ready if done.get(v.pk) == (run, True))


def status(proceeding) -> dict:
    todo, total, failed = pending(proceeding)
    return {"total": total, "checked": total - len(todo), "failed": failed}


def queue(proceeding_id: int) -> None:
    transaction.on_commit(lambda: async_task(TASK, proceeding_id), robust=True)


def tick() -> None:
    for proceeding in Proceeding.objects.filter(trashed_at__isnull=True).order_by("pk"):
        if pending(proceeding)[0]:
            queue(proceeding.pk)


@contextmanager
def _only_one(proceeding_id: int):
    """One batch per case at a time. The database drops the lock itself if the worker dies."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", [LOCK_SPACE, proceeding_id])
        held = cursor.fetchone()[0]
    try:
        yield held
    finally:
        if held:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [LOCK_SPACE, proceeding_id])


def scan_case(proceeding_id: int) -> None:
    proceeding = Proceeding.objects.filter(pk=proceeding_id, trashed_at__isnull=True).first()
    if proceeding is None:
        return
    with _only_one(proceeding_id) as held:
        if not held:
            return
        started = time.monotonic()
        todo, _, _ = pending(proceeding)
        done = 0
        for version, run_id in todo[:BATCH]:
            if done and time.monotonic() - started > BATCH_SECONDS:
                break
            _check(proceeding, version, run_id)
            done += 1
    if done and done < len(todo):
        queue(proceeding_id)


def _check(proceeding, version, run_id) -> None:
    failed = False
    found: list[OriginMatch] = []
    try:
        with transaction.atomic():
            found = _Comparer(proceeding, version, run_id).matches()
    except Exception:  # noqa: BLE001 - one unreadable item must not stop the rest; the pane counts it
        log.exception("Common-origin check failed for version %s", version.pk)
        failed = True
    with transaction.atomic():
        if not ExtractionRun.objects.filter(pk=run_id).exists():
            return
        OriginMatch.objects.filter(Q(version=version) | Q(other=version), proceeding=proceeding).delete()
        OriginMatch.objects.bulk_create(found, ignore_conflicts=True)
        OriginCheck.objects.update_or_create(proceeding=proceeding, version=version, defaults={
            "run_id": run_id, "rule": RULE, "failed": failed})


class _Comparer:
    def __init__(self, proceeding, version, run_id):
        self.proceeding, self.version = proceeding, version
        self.reading = load(version, ExtractionRun.objects.get(pk=run_id))
        self.own, self.quoted = self._store(self.reading)
        self.others = {v.pk: v for v in newest(proceeding) if v.pk != version.pk and v.blob_id != version.blob_id}
        self.runs = current_run_ids(list(self.others))
        self.mails: dict[int, EmailMessage] = {}

    @staticmethod
    def _store(reading: Reading):
        own, quoted = reading.prints()
        OriginPrint.objects.update_or_create(version=reading.version, defaults={
            "run": reading.run, "rule": RULE, "own": own, "quoted": quoted, "ocr": reading.ocr})
        return own, quoted

    # ------------------------------------------------------------ which items to compare

    def _overlapping(self) -> tuple[list[int], dict[int, set[int]], dict[int, tuple[int, bool]]]:
        mine = set(self.own) | set(self.quoted)
        if not mine:
            return [], {}, {}
        rows = OriginPrint.objects.filter(version_id__in=list(self.others), rule=RULE).filter(
            Q(own__overlap=list(mine)) | Q(quoted__overlap=list(mine)))
        ranked, shared, sizes = [], {}, {}
        for pk, own, quoted, ocr in rows.values_list("version_id", "own", "quoted", "ocr").iterator():
            shared[pk] = set(own) & set(self.own)
            sizes[pk] = (len(own), ocr)
            # The largest part of any one text found in another: own in own, a quote in an email, either way round.
            estimate = max(self._part(x, y) for x, y in
                           ((self.own, own), (self.quoted, own), (self.own, quoted)))
            if estimate >= MIN_ESTIMATE:
                ranked.append((-estimate, pk))
        return [pk for _, pk in sorted(ranked)[:MAX_CANDIDATES]], shared, sizes

    @staticmethod
    def _part(a, b) -> float:
        from .origin_text import mask_of

        both = set(a) & set(b)
        if not both:
            return 0.0
        step = max(mask_of(a), mask_of(b))
        smaller = min(sum(1 for h in a if h % step == 0), sum(1 for h in b if h % step == 0))
        return len(both) / max(1, smaller)

    def _linked(self) -> set[int]:
        """Emails with a recorded reply or forward link, or sent when a quote's heading says."""
        mail = self._mail(self.version.pk)
        ids: set[int] = set()
        if mail is not None:
            for a, b in ConversationLink.objects.filter(Q(source=mail) | Q(target=mail), target__isnull=False)\
                    .values_list("source__native_version_id", "target__native_version_id")[:MAX_CANDIDATES]:
                ids |= {a, b}
            if mail.message_id:
                ids |= set(EmailMessage.objects.filter(message_id=mail.message_id)
                           .values_list("native_version_id", flat=True)[:MAX_CANDIDATES])
        moments = [m for quote, _ in self.reading.quotes for m, _ in quote.when][:20]
        if moments:
            from datetime import UTC, timedelta

            near = Q()
            for m in moments:
                near |= Q(correspondence__sent_at__range=(
                    m.replace(tzinfo=UTC) - timedelta(hours=26), m.replace(tzinfo=UTC) + timedelta(hours=26)))
            named = {a for quote, _ in self.reading.quotes for a in quote.addresses}
            mails = EmailMessage.objects.filter(near, native_version_id__in=list(self.others))
            if named:
                mails = mails.order_by("pk").filter(correspondence__participants__address__in=named).distinct()
            ids |= set(mails.values_list("native_version_id", flat=True)[:MAX_CANDIDATES])
        return ids & set(self.others)

    def _mail(self, version_id) -> EmailMessage | None:
        if version_id not in self.mails:
            self.mails[version_id] = EmailMessage.objects.select_related("correspondence").filter(
                native_version_id=version_id).first()
        return self.mails[version_id]

    def _widespread(self, other_id, shared, sizes) -> bool:
        """Several further documents carry the same wording inside text of their own: standard wording."""
        common = shared.get(other_id) or set()
        if not common:
            return False
        users = 0
        for pk, theirs in shared.items():
            size, ocr = sizes[pk]
            if pk != other_id and not ocr and len(theirs & common) >= 0.8 * len(common) and size >= 1.15 * len(common):
                users += 1
        return users >= SPREAD

    # ------------------------------------------------------------ comparing

    def matches(self) -> list[OriginMatch]:
        order, shared, sizes = self._overlapping()
        candidates = list(dict.fromkeys([*order, *sorted(self._linked())]))
        candidates = [pk for pk in candidates if pk in self.runs]
        runs = ExtractionRun.objects.in_bulk([self.runs[pk] for pk in candidates])
        quoting: dict[int, tuple] = {}  # quote index -> (rank, other, match)
        out: dict[int, OriginMatch] = {}
        for pk in candidates:
            if self.runs[pk] not in runs:
                continue
            other = load(self.others[pk], runs[self.runs[pk]])
            wide = self._widespread(pk, shared, sizes)
            for index, (rank, match) in self._quotes(self.reading, other).items():
                if index not in quoting or rank > quoting[index][0]:
                    quoting[index] = rank, other, match
            back = self._quotes(other, self.reading)
            if back:
                _, match = max(back.values(), key=lambda r: r[0])
                out[pk] = self._row("quoted", other, self.reading, match, other.quotes[
                    next(i for i, r in back.items() if r[1] is match)][1])
                continue
            mine, theirs = self._mail(self.version.pk), self._mail(pk)
            same = bool(mine and theirs and mine.message_id and mine.message_id == theirs.message_id)
            similar = origin_compare.similar(self.reading.own, other.own, same_message=same, widespread=wide)
            if similar:
                out[pk] = self._row("similar", self.reading, other, similar, self.reading.own)
        # Each quoted message comes from one email: the best fit, not every email with the same words.
        for index, (_, other, match) in sorted(quoting.items()):
            row = self._row("quoted", self.reading, other, match, self.reading.quotes[index][1])
            kept = out.get(other.version.pk)
            if kept is None or kept.kind != "quoted" or kept.version_id != self.version.pk:
                out[other.version.pk] = row
            else:
                kept.passages += row.passages
        return list(out.values())

    def _quotes(self, reading: Reading, email: Reading) -> dict[int, tuple]:
        """Quoted messages of ``reading`` that come from ``email``: {quote index: (rank, match)}."""
        mail = self._mail(email.version.pk)
        if mail is None or not reading.quotes:
            return {}
        corr = mail.correspondence
        mine = self._mail(reading.version.pk)
        sent = mine.correspondence.sent_at if mine else None
        if sent and corr.sent_at and corr.sent_at > sent:
            return {}  # a message cannot quote a later one
        people = list(corr.participants.filter(role__in=[
            CorrespondenceParticipant.Role.FROM, CorrespondenceParticipant.Role.SENDER,
        ]).values_list("display_name", "address"))
        out = {}
        for index, (quote, doc) in enumerate(reading.quotes):
            named = origin_quotes.names_match(quote, people)
            when = origin_quotes.time_matches(quote.when, corr.sent_at)
            match = origin_compare.quoted(doc, email.own, named=named, when=when)
            if match:
                out[index] = ((when == "exact", bool(named), match.share, match.other_share, -email.version.pk), match)
        return out

    def _row(self, kind, first: Reading, second: Reading, match, doc) -> OriginMatch:
        own = match.own_words
        if kind == "quoted":
            covered = round(doc.weight * match.share)
            rest = first.own.weight if first.email else max(0, first.own.weight - covered)
            own = 0 if first.bare else round(rest / 2)
        return OriginMatch(
            proceeding=self.proceeding, kind=kind, version=first.version, other=second.version, run=first.run,
            other_run=second.run, share=match.share, other_share=match.other_share, own_words=own,
            passages=[{"a": pieces(doc.tokens, p.a), "b": pieces(second.own.tokens, p.b)} for p in match.passages],
        )
