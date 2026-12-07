"""Local embeddings, deterministic offline hash-embedding fallback, and hybrid retrieval."""

from __future__ import annotations

import hashlib
import json
import math
import urllib.error
import urllib.request
from typing import Any

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy

from caseorg_core.ai.models import AiProfile, PassageEmbedding, Snippet
from caseorg_core.ai.services import scope as ai_scope

HASH_MODEL_ID = "local-hash-v1"
DEFAULT_HASH_DIMS = 128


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
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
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


def _remote_embed(text: str, profile: AiProfile) -> tuple[list[float], str] | None:
    """Call a configured local Ollama or OpenAI-compatible embedding endpoint."""
    base = (profile.embedding_base_url or profile.base_url or "").rstrip("/")
    model = (profile.embedding_model_id or "").strip()
    if not base or not model or not profile.supports_embeddings:
        return None
    timeout = min(profile.timeout_s or 30, 30)

    if profile.kind == AiProfile.Kind.LOCAL_OLLAMA:
        url = f"{base}/api/embeddings"
        payload = {"model": model, "prompt": text[:8000]}
    else:
        url = f"{base}/v1/embeddings" if not base.endswith("/v1") else f"{base}/embeddings"
        payload = {"model": model, "input": text[:8000]}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None

    if "embedding" in body and isinstance(body["embedding"], list):
        return [float(x) for x in body["embedding"]], model
    data = body.get("data")
    if isinstance(data, list) and data and isinstance(data[0].get("embedding"), list):
        return [float(x) for x in data[0]["embedding"]], model
    return None


def embed_text(text: str, profile: AiProfile | None = None) -> tuple[list[float], str]:
    """Compute an embedding via ``profile`` when configured, falling back to local hash-embedding."""
    if profile is not None and profile.supports_embeddings:
        res = _remote_embed(text, profile)
        if res is not None:
            return res
    return hash_embed(text), HASH_MODEL_ID


def upsert_block_embedding(block: SourceBlock, profile: AiProfile | None = None) -> PassageEmbedding:
    vec, model_id = embed_text(block.search_text or block.text, profile=profile)
    emb, _ = PassageEmbedding.objects.update_or_create(
        block=block,
        defaults={"model_id": model_id, "dimensions": len(vec), "vector": vec},
    )
    return emb


def upsert_snippet_embedding(snippet: Snippet, profile: AiProfile | None = None) -> PassageEmbedding:
    combined = " ".join(
        part
        for part in [snippet.explanation, snippet.verbatim_text, " ".join(snippet.topic_tags or [])]
        if part
    )
    vec, model_id = embed_text(combined, profile=profile)
    emb, _ = PassageEmbedding.objects.update_or_create(
        snippet=snippet,
        defaults={"model_id": model_id, "dimensions": len(vec), "vector": vec},
    )
    return emb


def reindex_proceeding_embeddings(
    user, proceeding: Proceeding, profile: AiProfile | None = None, destination: str = policy.LOCAL_AI
) -> dict[str, Any]:
    """Recompute PassageEmbeddings for all permitted READY blocks and approved snippets in ``proceeding``."""
    allowed_ver_ids = ai_scope.permitted_version_ids(user, proceeding, destination=destination)
    versions = DocumentVersion.objects.filter(id__in=allowed_ver_ids).select_related("evidence_item")

    blocks_indexed = 0
    model_used = HASH_MODEL_ID
    for version in versions:
        run = current_run(version)
        if not run:
            continue
        for block in run.blocks.all():
            emb = upsert_block_embedding(block, profile=profile)
            model_used = emb.model_id
            blocks_indexed += 1

    snippets_indexed = 0
    for snippet in (
        Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED)
        .prefetch_related("snippet_anchors__anchor__version__evidence_item")
    ):
        if not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=destination):
            continue
        emb = upsert_snippet_embedding(snippet, profile=profile)
        model_used = emb.model_id
        snippets_indexed += 1

    return {
        "proceeding": proceeding.code,
        "blocks_indexed": blocks_indexed,
        "snippets_indexed": snippets_indexed,
        "model_id": model_used,
    }


def _keyword_score(normalized_query: str, tokens: list[str], text: str) -> float:
    norm_text = normalize_for_search(text or "")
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
) -> list[dict[str, Any]]:
    """Retrieve scoped passages (SourceBlocks + approved Snippets) combining keyword + vector similarity.

    Strictly filters through ``review.policy.decide(..., destination=destination)``
    before scoring or returning any text.
    """
    normalized = normalize_for_search(query or "")
    tokens = [t for t in normalized.split() if t]
    if not tokens:
        return []

    q_vec, q_model = embed_text(query, profile=profile)
    q_hash_vec = q_vec if q_model == HASH_MODEL_ID else hash_embed(query)

    allowed_ver_ids = ai_scope.permitted_version_ids(user, proceeding, destination=destination)
    versions = (
        DocumentVersion.objects.filter(id__in=allowed_ver_ids)
        .select_related("evidence_item")
        .order_by("id")
    )

    candidates: list[dict[str, Any]] = []

    # 1. SourceBlocks from each permitted version's newest READY run
    for version in versions:
        run = current_run(version)
        if not run:
            continue
        blocks = list(run.blocks.select_related("embedding").all())
        for block in blocks:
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
            candidates.append({
                "passage_id": f"block:{block.id}",
                "kind": "evidence_passage",
                "block_id": block.id,
                "anchor_id": None,
                "snippet_id": None,
                "label": version.evidence_item.label,
                "title": version.evidence_item.title,
                "version": version.number,
                "page": page,
                "quote": (block.text or "")[:1200],
                "explanation": "",
                "score": round(combined, 4),
                "keyword_score": round(kw, 4),
                "vector_score": round(vec_sim, 4),
                "match": match_reasons,
            })

    # 2. Approved Snippets in this proceeding (re-checked for destination policy)
    snippets = (
        Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED)
        .select_related("embedding", "source_version__evidence_item")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item")
    )
    for snippet in snippets:
        if not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=destination):
            continue
        combined_text = " ".join(
            p for p in [snippet.explanation, snippet.verbatim_text, " ".join(snippet.topic_tags or [])] if p
        )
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
        candidates.append({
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
        })

    candidates.sort(key=lambda c: (-c["score"], c["passage_id"]))
    return candidates[:limit]
