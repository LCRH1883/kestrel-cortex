"""Bounded, destination-scoped BGE-M3 index and exact cosine ranking."""

import hashlib
import math
from contextlib import closing
from itertools import islice
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models.functions import Left

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.embeddings import cosine_similarity
from caseorg_core.ai.services.local_settings import enabled as local_model_enabled
from caseorg_core.ai.services.local_embeddings import (
    BGE_BATCH, BGE_DIMENSIONS, BgeM3, LocalEmbeddingError, validated_vector,
)
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope as document_scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.review import policy

from .embedded import EmbeddedBgeM3
from .models import ChunkEmbedding

WINDOW = 1200
OVERLAP = 150
PAGE_WINDOWS = 256
MAX_SOURCE = 128_000
INDEX_REVISION = f"{BgeM3.identity}/codepoints-v1"
# BGE-M3 cosine floor calibrated on independent bilingual positives and no-answer
# queries. A passing score indicates retrieval similarity, never answer support.
MIN_SCORE = 0.45


@dataclass(frozen=True)
class Window:
    block_id: int
    start: int
    text: str
    source_hash: str

    @property
    def end(self) -> int:
        return self.start + len(self.text)

    @property
    def key(self) -> tuple[int, int]:
        return (self.block_id, self.start)


@dataclass
class Plan:
    windows: dict[tuple[int, int], Window]
    capped: bool = False


@dataclass(frozen=True)
class QueryVector:
    values: list[float]
    index_revision: str


def _embedded_enabled() -> bool:
    return local_model_enabled("search")


def _index_revision(model: BgeM3 | EmbeddedBgeM3) -> str:
    return f"{model.identity}/codepoints-v1"


def configured_model() -> BgeM3 | EmbeddedBgeM3:
    if not any(rollout.enabled(feature) for feature in (rollout.Feature.MEANING_SEARCH, rollout.Feature.COMBINED_SEARCH)):
        raise LocalEmbeddingError("The meaning index is disabled on this installation.")
    if _embedded_enabled():
        return EmbeddedBgeM3()
    port = str(getattr(settings, "CASEORG_SEARCH_OLLAMA_PORT", "") or "")
    if not port:
        raise LocalEmbeddingError("Meaning search is not enabled on this machine.")
    if not port.isascii() or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise LocalEmbeddingError("Invalid local meaning-search model port.")
    return BgeM3(int(port))


def _pages(user, proceeding, block_ids: set[int] | None = None):
    """Stream complete blocks. The working set is one page plus at most one bounded block."""
    plan = Plan({})
    if block_ids == set():
        return
    excluded = ai_scope.out_of_case_scope_query(proceeding)
    versions = document_scope.all_visible_versions(proceeding)
    if block_ids is not None:
        versions = versions.filter(pk__in=SourceBlock.objects.filter(pk__in=block_ids).values("run__version_id"))
    permitted = policy.readable_versions(user, proceeding, versions, policy.LOCAL_AI)
    ready = current_run_ids(permitted.values_list("pk", flat=True))
    runs = ExtractionRun.objects.filter(pk__in=ready.values()).select_related("version__evidence_item").order_by("pk")
    for run in runs.iterator(chunk_size=32):
        held = policy.blocked_blocks(run.version, run, policy.LOCAL_AI)
        blocks = run.blocks.exclude(pk__in=held).exclude(text="").exclude(block_type="sheet_row").order_by("order")
        if run.version.kind == DocumentVersion.Kind.DOCX:
            blocks = blocks.filter(page__isnull=True)
        if excluded is not None:
            blocks = blocks.exclude(pk__in=excluded)
        if block_ids is not None:
            blocks = blocks.filter(pk__in=block_ids)
        # Don't read megabytes from one malformed extraction into the request.
        for pk, text in blocks.annotate(prefix=Left("text", MAX_SOURCE + 1)).values_list("pk", "prefix").iterator(
            chunk_size=16
        ):
            if len(text) > MAX_SOURCE:
                plan.capped = True
                text = text[:MAX_SOURCE]
            source_hash = hashlib.sha256(text.encode()).hexdigest()
            for start in range(0, len(text), WINDOW - OVERLAP):
                passage = text[start:start + WINDOW]
                if passage.strip():
                    window = Window(pk, start, passage, source_hash)
                    plan.windows[window.key] = window
                if start + WINDOW >= len(text):
                    break
            if len(plan.windows) >= PAGE_WINDOWS:
                yield plan
                plan = Plan({})
    if plan.windows or plan.capped:
        yield plan


def _index_rows(plan: Plan, index_revision: str):
    return ChunkEmbedding.objects.filter(
        index_revision=index_revision,
        block_id__in={value.block_id for value in plan.windows.values()},
        source_hash__in={value.source_hash for value in plan.windows.values()},
        start__in={key[1] for key in plan.windows},
    ).order_by()


def _vectors(plan: Plan, index_revision: str):
    for pk, start, end, digest, raw in _index_rows(plan, index_revision).values_list(
        "block_id", "start", "end", "source_hash", "vector"
    ).iterator(chunk_size=32):
        window = plan.windows.get((pk, start))
        if window is None or window.end != end or window.source_hash != digest:
            continue
        vector = validated_vector(raw, dimensions=BGE_DIMENSIONS)
        if vector is not None:
            yield window, vector


def _scan(user, proceeding, block_ids=None, *, index_revision=INDEX_REVISION, pending=None, shortlist=()):
    """Validate each page independently, retaining only a batch or a shortlist."""
    indexed = eligible = 0
    capped = False
    keep = set()
    for page in _pages(user, proceeding, block_ids):
        keys = {window.key for window, _ in _vectors(page, index_revision)}
        indexed += len(keys)
        eligible += len(page.windows)
        capped |= page.capped
        if pending is not None and len(pending) < BGE_BATCH:
            missing = (w for key, w in page.windows.items() if key not in keys)
            pending.extend(islice(missing, BGE_BATCH - len(pending)))
        keep.update(w.key for w, _ in shortlist if w.key in keys and page.windows[w.key] == w)
    return {"indexed": indexed, "eligible": eligible, "capped": capped, "partial": capped or indexed < eligible}, keep


def _current_batch(user, proceeding, ids):
    return {k: w for page in _pages(user, proceeding, ids) for k, w in page.windows.items()}


def status(user, proceeding) -> dict:
    model = configured_model()
    model.check_model()
    return _scan(user, proceeding, index_revision=_index_revision(model))[0]


def index_next(user, proceeding) -> dict:
    model = configured_model()
    model.check_model()
    index_revision = _index_revision(model)
    pending = []
    coverage, _ = _scan(user, proceeding, index_revision=index_revision, pending=pending)
    if not pending:
        return {**coverage, "added": 0}

    ids = {window.block_id for window in pending}
    current = _current_batch(user, proceeding, ids)
    pending = [window for window in pending if current.get(window.key) == window]
    added = 0
    if pending:
        vectors = model.embed([window.text for window in pending])
        with transaction.atomic():
            current = _current_batch(user, proceeding, ids)
            ready = [
                ChunkEmbedding(block_id=window.block_id, index_revision=index_revision, source_hash=window.source_hash,
                               start=window.start, end=window.end, vector=vector)
                for window, vector in zip(pending, vectors, strict=True)
                if current.get(window.key) == window
            ]
            ChunkEmbedding.objects.bulk_create(
                ready, update_conflicts=True, unique_fields=["block", "index_revision", "start"],
                update_fields=["source_hash", "end", "vector"],
            )
            added = len(ready)
    return {**_scan(user, proceeding, index_revision=index_revision)[0], "added": added}


def query_vector(user, proceeding, query: str, block_ids: set[int] | None) -> QueryVector | None:
    model = configured_model()
    model.check_model()
    index_revision = _index_revision(model)
    for page in _pages(user, proceeding, block_ids):
        with closing(_vectors(page, index_revision)) as rows:
            if next(rows, None) is not None:
                break
    else:
        return None
    vector, = model.embed([query])
    return QueryVector(vector, index_revision)


def ranked(user, proceeding, vector: QueryVector | list[float] | None, *, block_ids: set[int] | None, limit: int):
    if vector is None:
        index_revision = _index_revision(EmbeddedBgeM3()) if _embedded_enabled() else INDEX_REVISION
        return [], _scan(user, proceeding, block_ids, index_revision=index_revision)[0]
    index_revision = vector.index_revision if isinstance(vector, QueryVector) else INDEX_REVISION
    values = vector.values if isinstance(vector, QueryVector) else vector
    top = []
    for page in _pages(user, proceeding, block_ids):
        best = {}
        for window, indexed_vector in _vectors(page, index_revision):
            score = cosine_similarity(values, indexed_vector)
            old = best.get(window.block_id)
            if math.isfinite(score) and score >= MIN_SCORE and (
                old is None or (score, -window.start) > (old[1], -old[0].start)
            ):
                best[window.block_id] = (window, score)
        top = sorted([*top, *best.values()], key=lambda row: (-row[1], row[0].block_id, row[0].start))[:limit]
    # Scoring may have outlived a grant, a reading or an index write.
    coverage, keep = _scan(user, proceeding, block_ids, index_revision=index_revision, shortlist=top)
    return [(w, score) for w, score in top if w.key in keep], coverage
