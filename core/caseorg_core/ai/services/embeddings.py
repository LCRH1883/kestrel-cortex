"""Local embeddings, deterministic offline hash-embedding fallback, and hybrid retrieval."""

from __future__ import annotations

import hashlib
import heapq
import math
import re
from collections import Counter
from functools import lru_cache
from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy

from caseorg_core.ai.models import AiProfile, PassageEmbedding, Snippet
from caseorg_core.ai.services import scope as ai_scope

from .local_embeddings import HASH_MODEL_ID, local_embedding_profile, remote_embed as _remote_embed

DEFAULT_HASH_DIMS = 128
QUOTES = "\"“”‘’「」『』"


@lru_cache(maxsize=200_000)
def _feature(text: str) -> int:
    """The same few word pieces come back on every page of a case, so each is hashed once."""
    return int.from_bytes(hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest(), "little")


def hash_embed(text: str, dims: int = DEFAULT_HASH_DIMS) -> list[float]:
    """Deterministic L2-normalized feature-hashing vector over words and character trigrams.

    Works offline with zero external dependencies and supports both Latin and CJK/Korean text.
    """
    norm = normalize_for_search(text or "")
    if not norm:
        return [0.0] * dims
    vec = [0.0] * dims
    tokens = norm.split()
    features: list[str] = []
    for tok in tokens:
        features.append(f"w:{tok}")
        padded = f"^{tok}$"
        if len(padded) >= 3:
            for i in range(len(padded) - 2):
                features.append(f"g:{padded[i : i + 3]}")
    for feat in features:
        val = _feature(feat)
        idx = val % dims
        sign = 1.0 if ((val >> 8) & 1) else -1.0
        weight = 2.0 if feat.startswith("w:") else 1.0
        vec[idx] += sign * weight
    norm_val = math.sqrt(sum(x * x for x in vec))
    if norm_val > 0:
        vec = [round(x / norm_val, 6) for x in vec]
    return vec


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def embed_text(text: str, profile: AiProfile | None = None) -> tuple[list[float], str]:
    """Compute an embedding via ``profile`` when configured, falling back to local hash-embedding."""
    if profile is not None and local_embedding_profile(profile):
        res = _remote_embed(text, profile)
        if res is not None:
            return res
    return hash_embed(text), HASH_MODEL_ID


def _snippet_text(snippet: Snippet) -> str:
    return " ".join(
        part for part in [snippet.explanation, snippet.verbatim_text, " ".join(snippet.topic_tags or [])] if part
    )


def _upsert_offline(text, **target):
    """Ordinary edits stay offline. Only a scoped reindex sends passages to a local model."""
    vec = hash_embed(text)
    emb, _ = PassageEmbedding.objects.update_or_create(
        **target, defaults={"model_id": HASH_MODEL_ID, "dimensions": len(vec), "vector": vec},
    )
    return emb


def upsert_block_embedding(block: SourceBlock) -> PassageEmbedding:
    return _upsert_offline(block.search_text or block.text, block=block)


def upsert_snippet_embedding(snippet: Snippet) -> PassageEmbedding:
    return _upsert_offline(_snippet_text(snippet), snippet=snippet)


class InvalidEmbeddingProfile(ValueError):
    """The requested profile is unavailable, stale, or unsuitable for local input."""


def _profile_current(profile):
    return local_embedding_profile(profile) and AiProfile.objects.filter(
        pk=profile.pk, enabled=True, supports_embeddings=True, destination=policy.LOCAL_AI,
        kind=profile.kind, base_url=profile.base_url, embedding_base_url=profile.embedding_base_url,
        embedding_model_id=profile.embedding_model_id,
    ).exists()


class _Indexer:
    """Bound failures to one request per reindex and report the models actually used."""

    def __init__(self, profile):
        self.profile = profile
        self.dimensions = None
        self.counts = Counter()

    def compute(self, text, **target):
        if self.profile and not _profile_current(self.profile):
            self.profile = None
        vec, model_id = embed_text(text, profile=self.profile)
        if model_id == HASH_MODEL_ID:
            self.profile = None
        elif self.dimensions is None:
            self.dimensions = len(vec)
        elif self.dimensions != len(vec):
            self.profile = None
            vec, model_id = hash_embed(text), HASH_MODEL_ID
        return PassageEmbedding(**target, model_id=model_id, dimensions=len(vec), vector=vec)

    def publish(self, embeddings, target):
        PassageEmbedding.objects.bulk_create(
            embeddings, update_conflicts=True, unique_fields=[target],
            update_fields=["model_id", "dimensions", "vector", "updated_at"],
        )
        self.counts.update(emb.model_id for emb in embeddings)


def reindex_proceeding_embeddings(
    user, proceeding: Proceeding, profile: AiProfile | None = None, destination: str = policy.LOCAL_AI
) -> dict[str, Any]:
    """Index current, permitted readings and approved snippets using only on-machine models."""
    if destination != policy.LOCAL_AI or (profile is not None and not _profile_current(profile)):
        raise InvalidEmbeddingProfile("Select an enabled local embedding model on this machine.")
    allowed_ver_ids = ai_scope.permitted_version_ids(user, proceeding, destination=destination)
    versions = DocumentVersion.objects.filter(id__in=allowed_ver_ids).select_related("evidence_item")
    index = _Indexer(profile)
    blocks_indexed = 0
    for version in versions.iterator(chunk_size=100):
        run = current_run(version)
        if not run:
            continue
        cursor = 0
        # Scope each network call separately. Hash-only work can use short batches.
        while ai_scope.is_version_allowed(user, version, proceeding, destination) and current_run(version) == run:
            size = 1 if index.profile else 100
            held = policy.blocked_blocks(version, run, destination)
            batch = list(run.blocks.filter(pk__gt=cursor).exclude(pk__in=held)
                         .only("pk", "text", "search_text").order_by("pk")[:size])
            if not batch:
                break
            pending = [index.compute(block.search_text or block.text, block=block) for block in batch]
            if (not ai_scope.is_version_allowed(user, version, proceeding, destination)
                    or current_run(version) != run):
                break
            held = policy.blocked_blocks(version, run, destination)
            ready = [emb for emb in pending if emb.block_id not in held]
            index.publish(ready, "block")
            blocks_indexed += len(ready)
            if len(batch) < size:
                break
            cursor = batch[-1].pk

    snippets_indexed = 0
    approved = Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED)
    for snippet in approved.iterator(chunk_size=100):
        if not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=destination):
            continue
        if not approved.filter(pk=snippet.pk, revision=snippet.revision).exists():
            continue
        pending = index.compute(_snippet_text(snippet), snippet=snippet)
        if (not approved.filter(pk=snippet.pk, revision=snippet.revision).exists()
                or not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=destination)):
            continue
        index.publish([pending], "snippet")
        snippets_indexed += 1

    return {
        "proceeding": proceeding.code,
        "blocks_indexed": blocks_indexed,
        "snippets_indexed": snippets_indexed,
        "model_id": "mixed" if len(index.counts) > 1 else next(iter(index.counts), HASH_MODEL_ID),
        "model_counts": dict(index.counts),
        "fallback_count": index.counts[HASH_MODEL_ID] if profile else 0,
    }


def _keyword_score(normalized_query: str, tokens: list[str], text: str) -> float:
    norm_text = normalize_for_search(text or "").replace("’", "'")
    if not norm_text or not tokens:
        return 0.0
    score = 0.0
    if normalized_query and normalized_query in norm_text:
        score += 1.5
    matched = sum(1 for t in tokens if t in norm_text)
    score += matched / len(tokens)
    return score


def hybrid_retrieve(
    user,
    proceeding: Proceeding,
    query: str,
    *,
    destination: str = policy.LOCAL_AI,
    limit: int = 8,
    profile: AiProfile | None = None,
    privilege_override=None,
    labels: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve scoped passages (SourceBlocks + approved Snippets) combining keyword + vector similarity.

    Strictly filters through ``review.policy.decide(..., destination=destination)``
    before scoring or returning any text. ``labels`` (evidence labels) only narrows the search to those items.
    """
    if limit < 1:
        return []
    scored = _score_passages(user, proceeding, query, destination, profile, privilege_override, labels)
    if labels:
        wanted = set(labels)
        scored = (hit for hit in scored if hit["label"] in wanted)
    # Keep only the requested hits while scanning a large case. Preserve the established tie order.
    ranked = heapq.nsmallest(limit, scored, key=lambda hit: (-hit["score"], hit["passage_id"]))
    return ai_scope.filter_ranked_passages(
        user, proceeding, ranked, destination, privilege_override=privilege_override,
    )


def _score_passages(user, proceeding, query, destination, profile, privilege_override, labels=None):
    # Quotation marks around a phrase are not part of its words, and either apostrophe is the same one.
    query = " ".join(filter(None, (t.strip(QUOTES) for t in (query or "").split())))
    normalized = normalize_for_search(query).replace("’", "'")
    tokens = normalized.split()
    if not tokens:
        return

    q_vec, q_model = embed_text(query, profile=profile)
    q_hash_vec = q_vec if q_model == HASH_MODEL_ID else hash_embed(query)

    by_run, blocks = ai_scope.readable_blocks(user, proceeding, destination, labels=labels or None)
    blocks = blocks.select_related("embedding").only(
        "id", "run_id", "page", "page_hint", "text", "search_text", "embedding__model_id", "embedding__vector",
    )
    for block in blocks.order_by("pk").iterator(chunk_size=100):
        version = by_run[block.run_id]
        kw = _keyword_score(normalized, tokens, block.search_text or block.text)
        emb = getattr(block, "embedding", None)
        if emb is not None and emb.vector:
            if emb.model_id == q_model and len(emb.vector) == len(q_vec):
                vec_sim = cosine_similarity(q_vec, emb.vector)
            elif emb.model_id == HASH_MODEL_ID and len(emb.vector) == len(q_hash_vec):
                vec_sim = cosine_similarity(q_hash_vec, emb.vector)
            else:
                vec_sim = cosine_similarity(q_hash_vec, hash_embed(block.search_text or block.text))
        else:
            vec_sim = cosine_similarity(q_hash_vec, hash_embed(block.search_text or block.text))

        combined = kw * 0.6 + max(0.0, vec_sim) * 0.8
        if kw <= 0 and vec_sim < 0.15:
            continue
        match_reasons = []
        if kw > 0:
            match_reasons.append("keyword")
        if vec_sim >= 0.15:
            match_reasons.append("embedding")
        page = block.page or block.page_hint or 1
        text = block.text or ""
        offset = 0
        if kw and len(text) > 1200:
            # Return the actual match even on a page much longer than the excerpt.
            for term in [normalized, *sorted(tokens, key=len, reverse=True)]:
                match = re.search(re.escape(term), text, re.IGNORECASE)
                if match:
                    offset = max(0, min(match.start() - 300, len(text) - 1200))
                    break
        yield {
            "passage_id": f"block:{block.id}",
            "kind": "evidence_passage",
            "block_id": block.id,
            "anchor_id": None,
            "snippet_id": None,
            "label": version.evidence_item.label,
            "title": version.evidence_item.title,
            "version": version.number,
            "page": page,
            "quote": text[offset:offset + 1200],
            "offset": offset,
            "explanation": "",
            "score": round(combined, 4),
            "keyword_score": round(kw, 4),
            "vector_score": round(vec_sim, 4),
            "match": match_reasons,
        }

    # 2. Approved Snippets in this proceeding (re-checked for destination policy)
    snippets = (
        Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED)
        .select_related("embedding", "source_version__evidence_item")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item")
    )
    if labels:
        snippets = snippets.filter(snippet_anchors__order=0, snippet_anchors__anchor__version__evidence_item__label__in=labels)
    for snippet in snippets.iterator(chunk_size=100):
        if labels and any(link.anchor.version.evidence_item.label not in labels
                          for link in snippet.snippet_anchors.all()):
            continue
        if not ai_scope.is_snippet_allowed(
            user, snippet, proceeding, destination=destination, privilege_override=privilege_override
        ):
            continue
        combined_text = _snippet_text(snippet)
        kw = _keyword_score(normalized, tokens, combined_text)
        emb = getattr(snippet, "embedding", None)
        if emb is not None and emb.vector:
            if emb.model_id == q_model and len(emb.vector) == len(q_vec):
                vec_sim = cosine_similarity(q_vec, emb.vector)
            elif emb.model_id == HASH_MODEL_ID and len(emb.vector) == len(q_hash_vec):
                vec_sim = cosine_similarity(q_hash_vec, emb.vector)
            else:
                vec_sim = cosine_similarity(q_hash_vec, hash_embed(combined_text))
        else:
            vec_sim = cosine_similarity(q_hash_vec, hash_embed(combined_text))

        combined = kw * 0.65 + max(0.0, vec_sim) * 0.85
        if kw <= 0 and vec_sim < 0.15:
            continue
        first_link = snippet.snippet_anchors.first()
        first_anchor = first_link.anchor if first_link else None
        label = first_anchor.version.evidence_item.label if first_anchor else ""
        ver_num = first_anchor.version.number if first_anchor else 1
        page = (first_anchor.page_start or 1) if first_anchor else 1
        match_reasons = ["approved_snippet"]
        if kw > 0:
            match_reasons.append("keyword")
        if vec_sim >= 0.15:
            match_reasons.append("embedding")
        yield {
            "passage_id": f"snippet:{snippet.id}",
            "kind": "approved_snippet",
            "block_id": None,
            "anchor_id": first_anchor.id if first_anchor else None,
            "snippet_id": snippet.id,
            "label": label,
            "title": snippet.explanation[:100] or f"Snippet #{snippet.id}",
            "version": ver_num,
            "page": page,
            "quote": snippet.verbatim_text[:1200],
            "explanation": snippet.explanation,
            "score": round(combined, 4),
            "keyword_score": round(kw, 4),
            "vector_score": round(vec_sim, 4),
            "match": match_reasons,
        }
