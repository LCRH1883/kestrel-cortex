import hashlib
import os

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection

from caseorg_core.ai.services.local_embeddings import (
    BGE_DIMENSIONS, BGE_DIGEST, BGE_MODEL, BgeM3, LocalEmbeddingError, _ContextOverflow,
)
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty
from caseorg_core.drafts.testing import client_for, make_text_source, revoke, setup_proceedings
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review.models import Restriction
from caseorg_core.search import semantic, trigrams
from caseorg_core.search.models import ChunkEmbedding
from caseorg_core.search.tests import find

INDEX_URL = "/api/proceedings/C1/search/meaning-index"


@pytest.fixture
def world(db, monkeypatch):
    user = setup_proceedings(monkeypatch)
    return user, Proceeding.objects.get(code="C1"), client_for(user)


@pytest.mark.django_db(transaction=True)
def test_fuzzy_uses_gin_and_returns_source_spelling(world):
    user, proceeding, client = world
    allowed = make_text_source(user, proceeding, "EV-3101", ["The approval was pending."], origin="ocr")
    make_text_source(user, Proceeding.objects.get(code="C3"), "EV-3102", ["The approavl was pending."])
    make_text_source(user, proceeding, "EV-3103", ["관리사무소 회의록 (합성 자료)"], origin="ocr")
    person = Party.objects.create(name="Parker Rowan", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=proceeding, party=person, role=ProceedingParty.Role.WITNESS,
                                    side=ProceedingParty.Side.NEUTRAL)
    PartyIdentifier.objects.create(party=person, kind=PartyIdentifier.Kind.ALIAS, value="Moraine")
    PartyIdentifier.objects.create(party=person, kind=PartyIdentifier.Kind.ALIAS, value="Sandstone",
                                    source=PartyIdentifier.Source.AI, verified=False)

    report = trigrams.capability()
    assert report.available and not report.ready
    fallback = find(client, "C1", "pending", mode="fuzzy", kinds="evidence_passage")
    assert fallback["results"][0]["match"] == ["keyword"]
    assert "Showing ordinary search" in fallback["notice"]
    # A failed concurrent build leaves an invalid index on the target table.
    with connection.cursor() as cursor, pytest.raises(IntegrityError):
        cursor.execute("CREATE UNIQUE INDEX CONCURRENTLY search_passage_trgm ON extraction_sourceblock (origin)")
    call_command("configure_trigram_search", "--install")
    cap = trigrams.capability()
    assert cap.ready
    assert client.get("/api/health").json()["checks"]["pg_trgm"]["ok"]
    with trigrams.scoring(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        sql_plan = trigrams.ranked(SourceBlock.objects.all(), trigrams.PASSAGE_EXPR, ["approavl"], cap.schema).explain()
        assert "search_passage_trgm" in sql_plan
    body = find(client, "C1", "approavl", mode="fuzzy", kinds="evidence_passage")
    [hit] = body["results"]
    assert hit["label"] == "EV-3101" and hit["origin"] == "ocr"
    assert hit["match"] == ["similar_spelling"] and hit["quote"] == "approval"
    start, end = hit["locator"]["start"], hit["locator"]["end"]
    assert allowed.extraction_runs.get().blocks.get().text[start:end] == "approval"
    [korean] = find(client, "C1", "관리사무쇼", mode="fuzzy", kinds="evidence_passage")["results"]
    assert korean["label"] == "EV-3103" and korean["quote"] == "관리사무소"
    [name] = find(client, "C1", "morane kind:person", mode="fuzzy")["results"]
    assert name["excerpt"] == "Moraine" and name["url"].endswith(f"person={person.pk}")
    assert not find(client, "C1", "sandstne kind:person", mode="fuzzy")["results"]
    assert not find(client, "C2", "morane kind:person", mode="fuzzy")["results"]
    assert not find(client, "C1", '"approavl"', mode="fuzzy", kinds="evidence_passage")["results"]
    assert find(client, "C1", "EV-3101", mode="fuzzy")["results"][0]["match"] == ["exact_label"]
    revoke("EV-3101", "C1")
    assert not find(client, "C1", "approavl", mode="fuzzy")["results"]


def test_optional_backends_preserve_ordinary_search(world, settings, monkeypatch):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3110", ["The approval was pending."])
    settings.CASEORG_SEARCH_OLLAMA_PORT = ""
    monkeypatch.setattr(trigrams, "capability", trigrams.Capability)
    lexical = find(client, "C1", "pending")
    for mode in ("fuzzy", "semantic", "hybrid"):
        result = find(client, "C1", "pending", mode=mode)
        assert result["results"] == lexical["results"]
        assert "Showing ordinary search" in result["notice"]
    response = client.get(INDEX_URL)
    assert response.json()["available"] is False and "no-store" in response["Cache-Control"]
    assert client.post(INDEX_URL).status_code == 503


@pytest.fixture
def fake_model(settings, monkeypatch):
    settings.CASEORG_SEARCH_OLLAMA_PORT = "11439"
    monkeypatch.setattr(BgeM3, "check_model", lambda self: None)
    calls = []

    def embed(self, texts):
        calls.extend(texts)
        return [[1.0, *([0.0] * (BGE_DIMENSIONS - 1))] for _ in texts]

    monkeypatch.setattr(BgeM3, "embed", embed)
    return calls


def test_similar_spelling_switch_bypasses_trigram_backend(world, settings, monkeypatch):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3111", ["The approval was pending."])
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"similar-spelling"}
    monkeypatch.setattr(trigrams, "capability", lambda: pytest.fail("disabled mode used trigrams"))

    result = find(client, "C1", "pending", mode="fuzzy")
    assert result["results"] == find(client, "C1", "pending")["results"]
    assert "disabled" in result["notice"]
    assert find(client, "C1", "EV-3111", mode="fuzzy")["results"][0]["match"] == ["exact_label"]


@pytest.mark.parametrize(("disabled", "mode", "other"), [
    ("meaning-search", "semantic", "hybrid"), ("combined-search", "hybrid", "semantic"),
])
def test_meaning_and_combined_switches_are_independent(world, fake_model, settings, monkeypatch, disabled, mode, other):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3112", ["The approval was pending."])
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {disabled}
    assert client.post(INDEX_URL).json()["added"] == 1
    fake_model.clear()
    result = find(client, "C1", "pending", mode=mode)
    assert result["results"] == find(client, "C1", "pending")["results"]
    assert "disabled" in result["notice"] and not fake_model
    assert "meaning" in find(client, "C1", "pending", mode=other)["results"][0]["match"]
    assert fake_model == ["pending"]

    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"meaning-search", "combined-search"}
    monkeypatch.setattr(BgeM3, "check_model", lambda self: pytest.fail("disabled index contacted the model"))
    assert client.get(INDEX_URL).json()["available"] is False
    assert client.post(INDEX_URL).status_code == 503
    assert ChunkEmbedding.objects.count() == 1


def test_partial_index_is_incremental_and_rejects_old_readings(world, fake_model):
    user, proceeding, client = world
    version = make_text_source(user, proceeding, "EV-3120", ["The maintenance approval was pending."] * 9)
    assert client.get(INDEX_URL).json()["indexed"] == 0
    first = client.post(INDEX_URL).json()
    assert (first["added"], first["indexed"], first["eligible"], first["partial"]) == (8, 8, 9, True)
    assert find(client, "C1", "maintenance approval", mode="semantic")["meaning_index"]["partial"]
    second = client.post(INDEX_URL).json()
    assert (second["added"], second["indexed"], second["partial"]) == (1, 9, False)
    assert client.post(INDEX_URL).json()["added"] == 0

    combined = find(client, "C1", "maintenance approval", mode="hybrid", kinds="evidence_passage")
    assert len(combined["results"]) == 9
    assert combined["results"][0]["match"] == ["keyword", "meaning"]
    assert not find(client, "C1", "maintenance approval case:C3", mode="hybrid")["results"]
    assert not find(client, "C1", "maintenance approval kind:draft", mode="semantic")["results"]

    old_block = version.extraction_runs.get().blocks.first()
    old_block.text = "Corrected maintenance approval."
    old_block.search_text = normalize_for_search(old_block.text)
    old_block.save(update_fields=["text", "search_text"])
    assert client.get(INDEX_URL).json()["indexed"] == 8
    assert client.post(INDEX_URL).json()["added"] == 1
    new_run = ExtractionRun.objects.create(version=version, generation=2, profile="test",
                                           status=ExtractionRun.Status.READY)
    new_run.blocks.create(order=0, text="Corrected new reading.", search_text="corrected new reading.")
    result = find(client, "C1", "maintenance approval", mode="semantic")
    assert result["meaning_index"]["indexed"] == 0
    assert not result["results"]


def test_damaged_index_rows_are_skipped_and_rebuilt(world, fake_model):
    user, proceeding, client = world
    sources = [f"Synthetic passage {i}." for i in range(6)]
    version = make_text_source(user, proceeding, "EV-3121", sources)
    assert client.post(INDEX_URL).json()["added"] == len(sources)

    rows = list(ChunkEmbedding.objects.filter(block__run__version=version).order_by("block__order"))
    valid_id = rows[0].block_id
    zeros = [0.0] * (BGE_DIMENSIONS - 1)
    invalid = [[1.0], [0.0, *zeros], ["1.0", *zeros], [True, *zeros], [1e200, *zeros]]
    for row, vector in zip(rows[1:], invalid, strict=True):
        row.vector = vector
    ChunkEmbedding.objects.bulk_update(rows[1:], ["vector"])

    status = client.get(INDEX_URL).json()
    assert status["indexed"] == 1 and status["eligible"] == len(sources) and status["partial"]
    result = find(client, "C1", "Related wording", mode="semantic", kinds="evidence_passage")
    [hit] = result["results"]
    assert hit["key"] == f"block:{valid_id}" and hit["match"] == ["meaning"]
    assert result["meaning_index"]["indexed"] == 1 and "only part" in result["notice"]

    fake_model.clear()
    repaired = client.post(INDEX_URL).json()
    assert repaired["added"] == len(invalid) and repaired["indexed"] == len(sources) and not repaired["partial"]
    assert fake_model == sources[1:]
    assert ChunkEmbedding.objects.filter(block__run__version=version).count() == len(sources)
    assert client.post(INDEX_URL).json()["added"] == 0
    assert find(client, "C1", "Related wording", mode="semantic", kinds="evidence_passage")["total"] == len(sources)


def test_weak_meaning_hits_abstain_without_suppressing_lexical_or_exact_hits(world, fake_model, monkeypatch):
    user, proceeding, client = world
    label = "EV-3121"
    passage = "Workshop staff assembled oak shelving."
    make_text_source(user, proceeding, label, [passage])
    tail = [0.0] * (BGE_DIMENSIONS - 2)

    def embed(self, texts):
        return [[1.0, 0.0, *tail] if text in (passage, "workshop storage") else [0.4, 0.9, *tail] for text in texts]

    monkeypatch.setattr(BgeM3, "embed", embed)
    assert client.post(INDEX_URL).json()["indexed"] == 1
    for mode in ("semantic", "hybrid"):
        absent = find(client, "C1", "missing invoice", mode=mode, kinds="evidence_passage")
        assert absent["results"] == [] and "semantic" in absent["effective_modes"]
        [strong] = find(client, "C1", "workshop storage", mode=mode, kinds="evidence_passage")["results"]
        assert strong["label"] == label and strong["match"] == ["meaning"]
        exact = find(client, "C1", label, mode=mode, limit=1)["results"][0]
        assert exact["label"] == label and exact["match"] == ["exact_label"]

    [lexical] = find(client, "C1", "oak shelving", mode="hybrid", kinds="evidence_passage")["results"]
    assert lexical["label"] == label and lexical["match"] == ["keyword"]


def test_entirely_damaged_index_falls_back_without_embedding_query(world, fake_model):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3121", ["The maintenance approval was pending."])
    assert client.post(INDEX_URL).json()["added"] == 1
    ChunkEmbedding.objects.update(vector=[0.0] * BGE_DIMENSIONS)
    fake_model.clear()

    result = find(client, "C1", "pending", mode="semantic", kinds="evidence_passage")
    [hit] = result["results"]
    assert hit["match"] == ["keyword"]
    assert result["meaning_index"] == {"indexed": 0, "eligible": 1, "capped": False, "partial": True}
    assert "Showing ordinary search" in result["notice"] and not fake_model


def test_capped_index_reports_partial_after_every_eligible_window_is_indexed(world, fake_model, monkeypatch):
    user, proceeding, client = world
    monkeypatch.setattr(semantic, "MAX_SOURCE", 2000)
    make_text_source(user, proceeding, "EV-3120", ["Synthetic text. " * 210])
    state = client.post(INDEX_URL).json()
    assert state["indexed"] == state["eligible"] == 2
    assert state["capped"] and state["partial"]
    assert client.post(INDEX_URL).json()["added"] == 0


def test_revoke_during_indexing_does_not_publish_chunks(world, fake_model, monkeypatch):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3130", ["The retained synthetic statement."])
    make_text_source(user, proceeding, "EV-3131", ["The withdrawn synthetic statement."])
    make_text_source(user, Proceeding.objects.get(code="C3"), "EV-3132", ["Never permitted to this case."])
    embed = BgeM3.embed

    def revoke_while_indexing(self, texts):
        revoke("EV-3131", "C1")
        return embed(self, texts)

    monkeypatch.setattr(BgeM3, "embed", revoke_while_indexing)
    response = client.post(INDEX_URL).json()
    assert (response["added"], response["eligible"]) == (1, 1)
    assert set(ChunkEmbedding.objects.values_list("block__run__version__evidence_item__label", flat=True)) == {"EV-3130"}
    assert all("Never permitted" not in text for text in fake_model)


@pytest.mark.parametrize(("mode", "scenario"), [
    ("semantic", "empty"), ("hybrid", "retained"), ("semantic", "offline"), ("hybrid", "offline"),
])
def test_scope_is_current_in_search_results_and_fallback(world, fake_model, monkeypatch, mode, scenario):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3130", ["The withdrawn synthetic statement."])
    if scenario == "retained":
        make_text_source(user, proceeding, "EV-3131", ["The retained synthetic statement."])
    assert client.post(INDEX_URL).json()["added"] == (2 if scenario == "retained" else 1)
    embed = BgeM3.embed

    def revoke_while_searching(self, texts):
        revoke("EV-3130", "C1")
        if scenario == "offline":
            raise LocalEmbeddingError("Local model stopped.")
        return embed(self, texts)

    monkeypatch.setattr(BgeM3, "embed", revoke_while_searching)
    result = find(client, "C1", "statement case:C1", mode=mode, kinds="evidence_passage")
    if scenario == "retained":
        [hit] = result["results"]
        assert hit["label"] == "EV-3131" and hit["match"] == ["keyword", "meaning"]
        assert result["coverage"]["visible_versions"] == result["meaning_index"]["eligible"] == result["total"] == 1
    else:
        assert not result["results"] and not result["counts"] and result["total"] == 0
        assert result["coverage"]["visible_versions"] == result["coverage"]["searchable_versions"] == 0
        assert "Showing ordinary search" in result["notice"]
        if scenario == "offline":
            assert "meaning_index" not in result
        else:
            assert result["meaning_index"]["eligible"] == result["meaning_index"]["indexed"] == 0


def test_local_ai_restriction_does_not_change_ordinary_visibility(world, fake_model, monkeypatch, settings):
    user, proceeding, client = world
    settings.REVIEW_POLICY_LOCAL_AI_PROTECTED = False
    version = make_text_source(user, proceeding, "EV-3130", ["The protected synthetic statement."])
    assert client.post(INDEX_URL).json()["added"] == 1
    embed = BgeM3.embed

    def restrict_while_searching(self, texts):
        Restriction.objects.create(item=version.evidence_item, category="private", audience="all", created_by=user)
        return embed(self, texts)

    monkeypatch.setattr(BgeM3, "embed", restrict_while_searching)
    result = find(client, "C1", "statement", mode="semantic", kinds="evidence_passage")
    [hit] = result["results"]
    assert hit["match"] == ["keyword"] and result["meaning_index"]["eligible"] == 0
    fake_model.clear()
    assert client.post(INDEX_URL).json()["added"] == 0 and not fake_model


def test_exact_and_literal_queries_do_not_call_meaning_model(world, fake_model, monkeypatch):
    user, proceeding, client = world
    make_text_source(user, proceeding, "EV-3130", ["The first synthetic statement."])
    assert client.post(INDEX_URL).json()["added"] == 1

    def unexpected_call(self):
        pytest.fail("Exact and literal lookups must not contact the model.")

    monkeypatch.setattr(BgeM3, "check_model", unexpected_call)
    for mode in ("semantic", "hybrid"):
        assert find(client, "C1", "EV-3130", mode=mode)["results"][0]["match"] == ["exact_label"]
        [hit] = find(client, "C1", '"synthetic statement"', mode=mode, kinds="evidence_passage")["results"]
        assert hit["match"] == ["literal"]


@pytest.mark.parametrize("bad", [[], [[0.1]], [[float("nan")] * BGE_DIMENSIONS]])
def test_batch_response_rejects_bad_shapes_and_values(monkeypatch, bad):
    def request(self, path, payload=None):
        if path == "/api/tags":
            return {"models": [{"name": BGE_MODEL, "digest": BGE_DIGEST}]}
        assert path == "/api/embed" and payload["input"] == ["synthetic"] and payload["truncate"] is False
        return {"model": BGE_MODEL, "embeddings": bad}

    monkeypatch.setattr(BgeM3, "_request", request)
    with pytest.raises(LocalEmbeddingError):
        BgeM3(11439).embed(["synthetic"])


def test_context_retry_keeps_both_halves_of_each_input(monkeypatch):
    source = ["short", "before after"]
    before = [1.0, 0.0] + [0.0] * (BGE_DIMENSIONS - 2)
    after = [0.0, 1.0] + [0.0] * (BGE_DIMENSIONS - 2)

    def request(self, path, payload=None):
        if path == "/api/tags":
            return {"models": [{"name": BGE_MODEL, "digest": BGE_DIGEST}]}
        assert path == "/api/embed" and payload["truncate"] is False
        if payload["input"] == source:
            raise _ContextOverflow
        assert payload["input"] == ["sh", "ort", "before", " after"]
        return {"model": BGE_MODEL, "embeddings": [before, before, before, after]}

    monkeypatch.setattr(BgeM3, "_request", request)
    short, split = BgeM3(11439).embed(source)
    assert short == before and split[:2] == [0.5, 0.5]


@pytest.mark.skipif(not os.environ.get("CASEORG_SEARCH_OLLAMA_PORT"), reason="requires isolated native BGE-M3")
def test_real_bge_m3_retrieves_rephrased_bilingual_and_tail_queries(world):
    user, proceeding, client = world
    documents = {
        "EV-3140": "The maintenance contractor sealed the leaking balcony membrane to stop rainwater infiltration.",
        "EV-3141": "납품이 늦어지자 담당자는 거래를 취소하고 구매 대금을 전액 돌려주기로 했다.",
        "EV-3142": ("The garden inventory lists rosemary, parsley, mint, and lavender. " * 37
                    + "The recycling crew isolated exhausted lithium cells for safe battery disposal."),
        "EV-3143": "The team changed the office mailing address and ordered new stationery.",
    }
    for label, text in documents.items():
        make_text_source(user, proceeding, label, [text])
    while (state := client.post(INDEX_URL).json())["partial"]:
        assert state["added"] > 0 and not state["capped"]
    for query, label in [
        ("who fixed the water damage on the terrace", "EV-3140"),
        ("발코니 누수를 누가 고쳤나요", "EV-3140"),
        ("refund after a late shipment", "EV-3141"),
        ("how to handle used batteries", "EV-3142"),
    ]:
        hits = find(client, "C1", query, mode="semantic", kinds="evidence_passage")["results"]
        assert hits and hits[0]["label"] == label, (query, [(h["label"], h["score"]) for h in hits])
        hit = hits[0]
        start, end = hit["locator"]["start"], hit["locator"]["end"]
        assert hit["match"] == ["meaning"] and hit["quote"] == documents[label][start:end]
        if label == "EV-3142":
            assert start > semantic.WINDOW and "battery disposal" in hit["quote"]
    revoke("EV-3141", "C1")
    hits = find(client, "C1", "refund after a late shipment", mode="semantic")["results"]
    assert not any(hit.get("label") == "EV-3141" for hit in hits)


def test_semantic_index_continues_after_512_windows_and_ranks_across_pages(world, fake_model):
    user, proceeding, client = world
    pages = [f"Inspection {n}" for n in range(512)] + ["Unique tail"]
    version = make_text_source(user, proceeding, "EV-3150", pages)
    blocks = list(version.extraction_runs.get().blocks.order_by("order"))
    other = [0.0, 1.0] + [0.0] * (BGE_DIMENSIONS - 2)
    ChunkEmbedding.objects.bulk_create([
        ChunkEmbedding(block=block, index_revision=semantic.INDEX_REVISION,
                       source_hash=hashlib.sha256(block.text.encode()).hexdigest(),
                       start=0, end=len(block.text), vector=other)
        for block in blocks[:-1]
    ], batch_size=32)
    state = client.post(INDEX_URL).json()
    assert state["added"] == 1 and state["eligible"] == state["indexed"] == len(pages)
    assert not state["partial"] and fake_model == ["Unique tail"]
    hits, coverage = semantic.ranked(user, proceeding, [1.0] + [0.0] * (BGE_DIMENSIONS - 1),
                                     block_ids=None, limit=1)
    assert hits[0][0].block_id == blocks[-1].pk and coverage["indexed"] == len(pages)


def test_embedded_index_does_not_reuse_ollama_rows(world, fake_model, monkeypatch):
    user, proceeding, client = world
    version = make_text_source(user, proceeding, "EV-3151", ["The synthetic report describes a garden."])
    block = version.extraction_runs.get().blocks.get()
    assert client.post(INDEX_URL).json()["added"] == 1

    use_embedded = True
    monkeypatch.setattr(semantic, "_embedded_enabled", lambda: use_embedded)
    monkeypatch.setattr(semantic.EmbeddedBgeM3, "check_model", lambda self: None)
    monkeypatch.setattr(semantic.EmbeddedBgeM3, "embed", BgeM3.embed)
    assert client.get(INDEX_URL).json()["indexed"] == 0
    assert client.post(INDEX_URL).json()["added"] == 1
    assert set(ChunkEmbedding.objects.filter(block=block).values_list("index_revision", flat=True)) == {
        semantic.INDEX_REVISION, semantic._index_revision(semantic.EmbeddedBgeM3()),
    }

    use_embedded = False
    assert client.get(INDEX_URL).json()["indexed"] == 1
    assert client.post(INDEX_URL).json()["added"] == 0
