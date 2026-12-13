"""Bounded, destination-scoped BGE-M3 index and exact cosine ranking."""

import hashlib
import math
from contextlib import closing
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models.functions import Left

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.embeddings import cosine_similarity
from caseorg_core.ai.services.local_embeddings import (
    BGE_BATCH, BGE_DIMENSIONS, BgeM3, LocalEmbeddingError, validated_vector,
)
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope as document_scope
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.review import policy

from .models import ChunkEmbedding

WINDOW = 1200
OVERLAP = 150
MAX_CHUNKS = 512
MAX_SOURCE = 128_000
INDEX_REVISION = f"{BgeM3.identity}/codepoints-v1"
MIN_SCORE = 0.32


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

    def coverage(self, indexed: int) -> dict:
        return {
            "indexed": indexed, "eligible": len(self.windows), "capped": self.capped,
            "partial": self.capped or indexed < len(self.windows),
        }


def configured_model() -> BgeM3:
    if not any(rollout.enabled(feature) for feature in (rollout.Feature.MEANING_SEARCH, rollout.Feature.COMBINED_SEARCH)):
        raise LocalEmbeddingError("The meaning index is disabled on this installation.")
    port = str(getattr(settings, "CASEORG_SEARCH_OLLAMA_PORT", "") or "")
    if not port:
        raise LocalEmbeddingError("Meaning search is not enabled on this machine.")
    if not port.isascii() or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise LocalEmbeddingError("Invalid local meaning-search model port.")
    return BgeM3(int(port))


def _plan(user, proceeding, block_ids: set[int] | None = None) -> Plan:
    plan = Plan({})
    if block_ids == set():
        return plan
    versions = document_scope.all_visible_versions(proceeding)
    if block_ids is not None:
        versions = versions.filter(pk__in=SourceBlock.objects.filter(pk__in=block_ids).values("run__version_id"))
    ready = current_run_ids(versions.values_list("pk", flat=True))
    runs = ExtractionRun.objects.filter(pk__in=ready.values()).select_related("version__evidence_item").order_by("pk")
    for run in runs:
        if not ai_scope.is_version_allowed(user, run.version, proceeding, policy.LOCAL_AI):
            continue
        held = policy.blocked_blocks(run.version, run, policy.LOCAL_AI)
        blocks = run.blocks.exclude(pk__in=held).exclude(text="").exclude(block_type="sheet_row").order_by("order")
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
                    if len(plan.windows) >= MAX_CHUNKS:
                        plan.capped = True
                        return plan
                    window = Window(pk, start, passage, source_hash)
                    plan.windows[window.key] = window
                if start + WINDOW >= len(text):
                    break
    return plan


def _index_rows(plan: Plan):
    return ChunkEmbedding.objects.filter(
        index_revision=INDEX_REVISION,
        block_id__in={value.block_id for value in plan.windows.values()},
        source_hash__in={value.source_hash for value in plan.windows.values()},
        start__in={key[1] for key in plan.windows},
    ).order_by()


def _vectors(plan: Plan):
    for pk, start, end, digest, raw in _index_rows(plan).values_list(
        "block_id", "start", "end", "source_hash", "vector"
    ).iterator(chunk_size=32):
        window = plan.windows.get((pk, start))
        if window is None or window.end != end or window.source_hash != digest:
            continue
        vector = validated_vector(raw, dimensions=BGE_DIMENSIONS)
        if vector is not None:
            yield window, vector


def _indexed(plan: Plan) -> set[tuple[int, int]]:
    return {window.key for window, _ in _vectors(plan)}


def status(user, proceeding) -> dict:
    model = configured_model()
    model.check_model()
    plan = _plan(user, proceeding)
    return plan.coverage(len(_indexed(plan)))


def index_next(user, proceeding) -> dict:
    model = configured_model()
    model.check_model()
    plan = _plan(user, proceeding)
    indexed = _indexed(plan)
    pending = [window for key, window in plan.windows.items() if key not in indexed][:BGE_BATCH]
    if not pending:
        return {**plan.coverage(len(indexed)), "added": 0}

    ids = {window.block_id for window in pending}
    current = _plan(user, proceeding, ids)
    pending = [window for window in pending if current.windows.get(window.key) == window]
    added = 0
    if pending:
        vectors = model.embed([window.text for window in pending])
        with transaction.atomic():
            current = _plan(user, proceeding, ids)
            ready = [
                ChunkEmbedding(block_id=window.block_id, index_revision=INDEX_REVISION, source_hash=window.source_hash,
                               start=window.start, end=window.end, vector=vector)
                for window, vector in zip(pending, vectors, strict=True)
                if current.windows.get(window.key) == window
            ]
            ChunkEmbedding.objects.bulk_create(
                ready, update_conflicts=True, unique_fields=["block", "index_revision", "start"],
                update_fields=["source_hash", "end", "vector"],
            )
            added = len(ready)
    updated = _plan(user, proceeding)
    return {**updated.coverage(len(_indexed(updated))), "added": added}


def query_vector(user, proceeding, query: str, block_ids: set[int] | None) -> list[float] | None:
    model = configured_model()
    model.check_model()
    with closing(_vectors(_plan(user, proceeding, block_ids))) as rows:
        if next(rows, None) is None:
            return None
    vector, = model.embed([query])
    return vector


def ranked(user, proceeding, vector: list[float] | None, *, block_ids: set[int] | None, limit: int):
    plan = _plan(user, proceeding, block_ids)
    if vector is None:
        return [], plan.coverage(len(_indexed(plan)))
    best: dict[int, tuple[Window, float]] = {}
    for window, indexed_vector in _vectors(plan):
        score = cosine_similarity(vector, indexed_vector)
        if math.isfinite(score) and score >= MIN_SCORE and (
            window.block_id not in best or score > best[window.block_id][1]
        ):
            best[window.block_id] = (window, score)
    top = sorted(best.values(), key=lambda row: (-row[1], row[0].block_id, row[0].start))[:limit]
    # Scoring may have outlived a grant, a reading or an index write. Recheck before returning offsets or coverage.
    current = _plan(user, proceeding, block_ids)
    indexed = _indexed(current)
    hits = [(window, score) for window, score in top
            if window.key in indexed and current.windows.get(window.key) == window]
    return hits, current.coverage(len(indexed))
