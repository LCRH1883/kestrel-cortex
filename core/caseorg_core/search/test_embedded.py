import hashlib
from types import SimpleNamespace
import sys

import pytest

from caseorg_core.ai.services.local_embeddings import BGE_DIMENSIONS, BgeM3, LocalEmbeddingError

from . import embedded, semantic
from . import embedded_model as engine


@pytest.fixture
def pinned_blob(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.gguf"
    data = b"synthetic GGUF"
    path.write_bytes(data)
    monkeypatch.setattr(engine, "model_path", lambda: path)
    monkeypatch.setattr(engine, "MODEL_DIGEST", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(engine, "MODEL_SIZE", len(data))
    monkeypatch.setattr(engine, "_loaded", None)
    yield path
    engine._close_model()


def test_model_is_verified_before_loading_and_rejects_replacement(pinned_blob, monkeypatch):
    calls = []

    def load(**options):
        calls.append(options)
        return SimpleNamespace(
            n_embd=lambda: BGE_DIMENSIONS, close=lambda: None,
            embed=lambda text, **kwargs: [1.0] * BGE_DIMENSIONS,
        )

    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=load, llama_supports_gpu_offload=lambda: False))
    assert engine.answer([]) == [] and engine.loaded()
    assert len(engine.answer(["Synthetic text"])[0]) == engine.DIMENSIONS == BGE_DIMENSIONS
    assert len(calls) == 1 and calls[0]["use_mmap"] is False and not engine.replaced()
    pinned_blob.write_bytes(b"x" * engine.MODEL_SIZE)
    assert engine.replaced()
    with pytest.raises(engine.Unavailable, match="failed verification"):
        engine.answer(["Synthetic text"])
    assert len(calls) == 1 and not engine.loaded()


@pytest.mark.parametrize("texts", [[], ["  "], ["x" * 1201], ["x"] * 9])
def test_text_outside_the_bounds_never_starts_the_model(monkeypatch, texts):
    monkeypatch.setattr(embedded._helper, "start", lambda: pytest.fail("helper started"))
    with pytest.raises(LocalEmbeddingError, match="outside the local search bounds"):
        embedded.EmbeddedBgeM3().embed(texts)


def test_the_meaning_index_stays_valid():
    assert embedded.EmbeddedBgeM3.identity == (
        "embedded-bge-m3-v1@daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c")


def test_availability_checks_only_for_local_prerequisites(pinned_blob, monkeypatch):
    monkeypatch.setattr(embedded, "find_spec", lambda module: object())
    monkeypatch.setattr(embedded._helper, "start", lambda: pytest.fail("availability loaded the model"))
    assert embedded.available()
    pinned_blob.unlink()
    assert not embedded.available()


def test_meaning_index_keeps_query_revision_across_backend_switch(settings, monkeypatch):
    settings.CASEORG_SEARCH_OLLAMA_PORT = "11439"
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = set()
    use_embedded = True
    monkeypatch.setattr(semantic, "_embedded_enabled", lambda: use_embedded)
    assert isinstance(semantic.configured_model(), embedded.EmbeddedBgeM3)
    window = semantic.Window(1, 0, "Synthetic source", "test-digest")
    page = semantic.Plan({window.key: window})
    monkeypatch.setattr(semantic, "_pages", lambda *args: iter([page]))
    vector = [1.0] * BGE_DIMENSIONS
    revisions = []

    def vectors(page, revision):
        revisions.append(revision)
        yield window, vector

    monkeypatch.setattr(semantic, "_vectors", vectors)
    monkeypatch.setattr(embedded.EmbeddedBgeM3, "check_model", lambda self: None)
    monkeypatch.setattr(embedded.EmbeddedBgeM3, "embed", lambda self, texts: [vector])

    query = semantic.query_vector(None, None, "Synthetic query", None)
    assert query.index_revision != semantic.INDEX_REVISION
    use_embedded = False
    assert isinstance(semantic.configured_model(), BgeM3)
    hits, coverage = semantic.ranked(None, None, query, block_ids=None, limit=1)
    assert hits[0][0] == window and coverage["indexed"] == 1
    assert revisions == [query.index_revision] * 3
