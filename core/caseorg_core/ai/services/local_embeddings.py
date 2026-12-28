"""Loopback-only client for optional on-machine embedding models."""

import json
import math
import re
from dataclasses import dataclass
from http import client
from urllib.parse import urlsplit

from caseorg_core.ai.models import AiProfile

HASH_MODEL_ID = "local-hash-v1"
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_DIMENSIONS = 16_384
BGE_MODEL = "bge-m3:latest"
BGE_DIGEST = "7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab"
BGE_DIMENSIONS = 1024
BGE_BATCH = 8


class LocalEmbeddingError(ValueError):
    """An optional local model could not service the request."""


class _ContextOverflow(LocalEmbeddingError):
    pass


def _endpoint(profile: AiProfile):
    model = (profile.embedding_model_id or "").strip().casefold()
    base = profile.embedding_base_url or profile.base_url
    if (
        not profile.enabled or not profile.supports_embeddings
        or profile.destination != AiProfile.Destination.LOCAL_AI
        or profile.kind not in AiProfile.LOCAL_ONLY_KINDS | {AiProfile.Kind.OPENAI_COMPATIBLE}
        or model == HASH_MODEL_ID
    ):
        return None
    return loopback_endpoint(base, model)


def loopback_endpoint(base, model):
    if (
        not model.strip() or re.search(r"[-:]cloud(?:$|[:.-])", model.strip().casefold())
        or not base or not base.isascii() or not base.isprintable() or " " in base
    ):
        return None
    try:
        url = urlsplit(base)
        port = url.port
    except ValueError:
        return None
    if (
        url.scheme not in {"http", "https"} or port == 0 or "?" in base or "#" in base
        or not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", url.netloc.lower())
    ):
        return None
    # Pin localhost to a loopback address. Never resolve it through DNS or reuse raw URL authority.
    host = "::1" if url.hostname == "::1" else "127.0.0.1"
    return url.scheme, host, port, url.path.rstrip("/")


def local_embedding_profile(profile: AiProfile) -> bool:
    return _endpoint(profile) is not None


def validated_vector(values: object, *, dimensions: int | None = None) -> list[float] | None:
    """Return a numeric vector with a usable norm for cosine similarity."""
    if not isinstance(values, list) or not 0 < len(values) <= MAX_DIMENSIONS:
        return None
    if dimensions is not None and len(values) != dimensions:
        return None
    if any(type(value) not in (float, int) for value in values):
        return None
    try:
        vector = [float(value) for value in values]
    except OverflowError:
        return None
    norm2 = sum(value * value for value in vector)
    return vector if math.isfinite(norm2) and norm2 > 0 else None


def _vector(body) -> list[float] | None:
    if not isinstance(body, dict):
        return None
    values = body.get("embedding")
    data = body.get("data")
    if values is None and isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        values = data[0].get("embedding")
    return validated_vector(values)


def remote_embed(text: str, profile: AiProfile) -> tuple[list[float], str] | None:
    """Call the validated loopback address directly, without proxies or redirect handling."""
    endpoint = _endpoint(profile)
    if not endpoint:
        return None
    scheme, host, port, path = endpoint
    model = profile.embedding_model_id.strip()
    if profile.kind == AiProfile.Kind.LOCAL_OLLAMA:
        path += "/api/embeddings"
        payload = {"model": model, "prompt": text[:8000]}
    else:
        path += "/embeddings" if path.endswith("/v1") else "/v1/embeddings"
        payload = {"model": model, "input": text[:8000]}
    transport = client.HTTPSConnection if scheme == "https" else client.HTTPConnection
    connection = transport(host, port, timeout=min(profile.timeout_s or 30, 30))
    try:
        connection.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        with connection.getresponse() as response:
            if response.status != 200:
                return None
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return None
        vector = _vector(json.loads(raw))
        return (vector, model) if vector else None
    except (client.HTTPException, OSError, ValueError, OverflowError, RecursionError):
        return None
    finally:
        connection.close()


@dataclass(frozen=True)
class BgeM3:
    """Pinned, cloud-disabled Ollama instance configured by the local operator."""

    port: int
    identity = f"{BGE_MODEL}@{BGE_DIGEST}"

    def _request(self, path: str, payload: dict | None = None) -> dict:
        conn = client.HTTPConnection("127.0.0.1", self.port, timeout=30 if payload else 3)
        try:
            conn.request("POST" if payload else "GET", path, body=json.dumps(payload) if payload else None,
                         headers={"Content-Type": "application/json"})
            with conn.getresponse() as response:
                status = response.status
                if status not in (200, 400):
                    raise LocalEmbeddingError(f"Local Ollama returned HTTP {status}.")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("Response exceeds limit.")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Response must be an object.")
        except LocalEmbeddingError:
            raise
        except (client.HTTPException, OSError, ValueError, RecursionError):
            raise LocalEmbeddingError("Local Ollama did not return a usable response.") from None
        finally:
            conn.close()
        if status == 400:
            error = data.get("error")
            if isinstance(error, str) and "context length" in error.casefold():
                raise _ContextOverflow("Input exceeds local model context.")
            raise LocalEmbeddingError("Local Ollama rejected the embedding input.")
        return data

    def check_model(self) -> None:
        models = self._request("/api/tags").get("models")
        if not isinstance(models, list) or not any(
            isinstance(model, dict) and model.get("name") == BGE_MODEL and model.get("digest") == BGE_DIGEST
            and not model.get("remote_host") and not model.get("remote_model")
            for model in models
        ):
            raise LocalEmbeddingError("The pinned local BGE-M3 model is not installed.")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not 0 < len(texts) <= BGE_BATCH or any(not text.strip() or len(text) > 1200 for text in texts):
            raise LocalEmbeddingError("Embedding input is outside the local search bounds.")
        self.check_model()
        vectors = self._embed(texts, retry=True)
        self.check_model()
        return vectors

    def _embed(self, texts: list[str], *, retry: bool) -> list[list[float]]:
        try:
            data = self._request("/api/embed", {
                "model": BGE_MODEL, "input": texts, "truncate": False, "options": {"num_ctx": 8192},
            })
        except _ContextOverflow:
            if not retry:
                raise
            # Keep canonical source offsets; weight the two exact halves by length.
            # At most two extra batched requests even when every input is split.
            offsets = []
            parts = []
            for text in texts:
                midpoint = len(text) // 2
                start = len(parts)
                parts.extend(part for part in (text[:midpoint], text[midpoint:]) if part.strip())
                offsets.append((start, len(parts)))
            partial = [vector for i in range(0, len(parts), BGE_BATCH)
                       for vector in self._embed(parts[i:i + BGE_BATCH], retry=False)]
            vectors = []
            for start, end in offsets:
                lengths = list(map(len, parts[start:end]))
                vector = [sum(n * x for n, x in zip(lengths, values)) / sum(lengths)
                          for values in zip(*partial[start:end])]
                if validated_vector(vector, dimensions=BGE_DIMENSIONS) is None:
                    raise LocalEmbeddingError("Local Ollama returned incompatible partial vectors.")
                vectors.append(vector)
            return vectors
        values = data.get("embeddings")
        if data.get("model") != BGE_MODEL or not isinstance(values, list) or len(values) != len(texts):
            raise LocalEmbeddingError("Local Ollama returned an unexpected model or embedding batch size.")
        out = []
        for value in values:
            vector = validated_vector(value, dimensions=BGE_DIMENSIONS)
            if vector is None:
                raise LocalEmbeddingError("Local Ollama returned an invalid BGE-M3 vector.")
            out.append(vector)
        return out
