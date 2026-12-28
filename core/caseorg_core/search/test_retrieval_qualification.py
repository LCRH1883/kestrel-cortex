"""Opt-in live BGE evaluation through the API on a fixed synthetic corpus."""

import json
import os
from math import ceil
from statistics import mean, median
from time import perf_counter

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts.testing import client_for, make_text_source, setup_proceedings
from caseorg_core.search.retrieval_judgments import NO_ANSWER, SCENARIOS
from caseorg_core.search.semantic import configured_model
from caseorg_core.search.tests import find

INDEX_URL = "/api/proceedings/C1/search/meaning-index"
K = 5


def _index(client, passages):
    started = perf_counter()
    indexed = 0
    while indexed < passages:
        response = client.post(INDEX_URL)
        assert response.status_code == 200, response.content
        state = response.json()
        assert not state["capped"] and state["eligible"] == passages
        assert state["indexed"] > indexed, state
        indexed = state["indexed"]
    assert not state["partial"]
    return perf_counter() - started


def _request(client, query, mode):
    start = perf_counter()
    response = find(client, "C1", query, mode=mode, kinds="evidence_passage", limit=K)
    elapsed = perf_counter() - start
    assert "semantic" in response["effective_modes"] and not response["notice"], response["notice"]
    return response["results"], elapsed


def _score(samples):
    return {
        "answerable_queries": len(samples),
        "top_1_accuracy": mean(rank == 1 for _, rank, _ in samples),
        # Exactly one judged relevant passage per answerable query.
        "recall_at_5": mean(rank is not None for _, rank, _ in samples),
        "mrr_at_5": mean(1 / rank if rank else 0 for _, rank, _ in samples),
        "missed_queries": [query for query, rank, _ in samples if rank is None],
    }


def _rank_judgments(client, mode, judgments, passages):
    for query, label in judgments:
        results, elapsed = _request(client, query, mode)
        ranks = [hit["label"] for hit in results]
        rank = ranks.index(label) + 1 if label in ranks else None
        if rank is not None:
            hit = results[rank - 1]
            start, end = (hit["locator"][offset] for offset in ("start", "end"))
            assert hit["quote"] == passages[label][start:end]
        yield query, rank, elapsed


def _measure(client, mode, grouped, absent, passages):
    by_source = {
        source: list(_rank_judgments(client, mode, judgments, passages))
        for source, judgments in grouped.items()
    }
    samples = by_source["en"] + by_source["ko"]
    no_answer = [_request(client, query, mode) for query in absent]
    times = sorted([elapsed for _, _, elapsed in samples] + [elapsed for _, elapsed in no_answer])
    return {
        **_score(samples),
        "by_source_language": {source: _score(ranked) for source, ranked in by_source.items()},
        "no_answer_queries": len(no_answer),
        "no_answer_with_results": sum(bool(hits) for hits, _ in no_answer),
        "p50_seconds": median(times),
        "p95_seconds": times[ceil(len(times) * 0.95) - 1],
    }


@pytest.mark.skipif(not os.environ.get("CASEORG_SEARCH_OLLAMA_PORT"), reason="requires isolated local BGE-M3")
@pytest.mark.parametrize("profile", [
    "smoke",
    pytest.param("qualification", marks=pytest.mark.skipif(
        os.environ.get("CASEORG_QUALIFY_RETRIEVAL") != "1", reason="opt-in 108-query relevance qualification",
    )),
])
@pytest.mark.django_db
def test_bilingual_retrieval_api(monkeypatch, settings, profile):
    """Smoke measures eight answerable requests. Qualification scores 108 queries per mode."""
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    user = setup_proceedings(monkeypatch)
    client = client_for(user)
    proceeding = Proceeding.objects.get(code="C1")
    passages = {}
    judgments = {}
    exact_labels = []
    scenarios = SCENARIOS[:4] if profile == "smoke" else SCENARIOS
    for idx, (relevant, foil, english, korean) in enumerate(scenarios):
        label = f"EV-{6200 + 2 * idx}"
        exact_labels.append(label)
        for passage_label, text in ((label, relevant), (f"EV-{6201 + 2 * idx}", foil)):
            passages[passage_label] = text
            make_text_source(user, proceeding, passage_label, [text])
        if profile == "smoke" and idx >= 2:
            continue
        source_language = "en" if idx % 2 == 0 else "ko"
        for query_language, queries in (("en", english), ("ko", korean)):
            group = (query_language, source_language)
            sample = queries[:1] if profile == "smoke" else queries
            judgments.setdefault(group, []).extend((query, label) for query in sample)

    index_seconds = _index(client, len(passages))
    metrics = {}
    for mode in ("semantic", "hybrid"):
        _request(client, "supplier inventory records", mode)
        for language in ("en", "ko"):
            grouped = {source: judgments[language, source] for source in ("en", "ko")}
            absent = NO_ANSWER[language] if profile == "qualification" else NO_ANSWER[language][:1]
            metrics[f"{mode}/{language}"] = _measure(client, mode, grouped, absent, passages)
        for label in exact_labels:
            result = find(client, "C1", label, mode=mode, limit=1)
            assert result["results"][0]["label"] == label
            assert "exact_label" in result["results"][0]["match"]

    print("Synthetic retrieval API", json.dumps({
        "profile": profile,
        "model": configured_model().identity,
        "passages": len(passages),
        "index_seconds": index_seconds,
        "per_mode_and_query_language": metrics,
    }, ensure_ascii=False, sort_keys=True))

    if profile == "smoke":
        assert all(report["recall_at_5"] == 1.0 for report in metrics.values())
    else:
        assert all(report["answerable_queries"] >= 50 for report in metrics.values())
        assert all(metrics[f"semantic/{language}"]["recall_at_5"] >= 0.85 for language in ("en", "ko"))
        assert all(report["no_answer_with_results"] == 0 for report in metrics.values())
