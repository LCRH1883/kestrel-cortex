"""Opt-in timing rehearsal over synthetic extracted pages; never a CI timing gate."""

import json
import os
import sys
from itertools import product
from math import ceil
from statistics import median
from time import perf_counter

import pytest
from django.core.management import call_command
from django.db import connection

from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts.testing import client_for, make_text_source, revoke, setup_proceedings
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.search import semantic
from caseorg_core.search.models import ChunkEmbedding
from caseorg_core.search.tests import find

DOCUMENTS = 100
PAGES = 100
LIMIT = 20
LANGUAGES = {
    "en": (
        ("terrace", "maritime", "warehouse", "orchard", "station"),
        ("inspection", "shipment", "ledger", "handover", "inventory"),
        (("approval", "approavl"), ("reimbursement", "reimbursment"), ("electrician", "electrcian"),
         ("arbitration", "arbitraton"), ("ventilation", "ventilaton")),
        "The draft {place} {subject} describes the day's activities. The staff recorded the work in order, "
        "checked the quantities and scheduled a follow-up. The final report records observations from both shifts.",
    ),
    "ko": (
        ("관리사무소", "도서관", "물류창고", "정비공장", "주민센터"),
        ("회의록", "점검기록", "납품명세", "시설안내", "업무보고"),
        (("안전관리", "안전관라"), ("비용정산", "비용정샨"), ("승인서류", "승인서루"),
         ("환불신청", "환불신쳥"), ("전기공사", "전기공샤")),
        "{place} {subject} 합성 자료입니다. 담당자는 오전과 오후의 작업 내용과 수량을 기록했습니다. "
        "마지막으로 진행 상황을 확인하고 후속 일정을 정리했습니다.",
    ),
}


def corpus(user, case):
    probes = {}
    targets = {}
    background = {}
    for language, (places, subjects, spellings, prose) in LANGUAGES.items():
        background[language] = [
            (f"{place} {subject}", prose.format(place=place, subject=subject))
            for place, subject in product(places, subjects)
        ]
        probes[language] = []
        for place, (word, typo) in product(places, spellings):
            number = 50 + len(targets)
            label, page = f"EV-{8000 + number}", 95 + number % 6
            text = f"{word}: {prose.format(place=place, subject=subjects[number % len(subjects)])}"
            targets[number] = (page, text)
            probes[language].append((f"{word} {place}", f"{typo} {place}", label, page, word, text))

    labels = set()
    kinds = tuple(LANGUAGES)
    for number in range(DOCUMENTS):
        label = f"EV-{8000 + number}"
        pages = []
        for page in range(PAGES):
            language = kinds[page % len(kinds)]
            fixed = background[language]
            _, paragraph = fixed[(number + page // len(kinds)) % len(fixed)]
            pages.append(f"{paragraph} {number + 1}/{page + 1}.")
        if number in targets:
            page, text = targets[number]
            pages[page - 1] = text
        make_text_source(user, case, label, pages)
        labels.add(label)
    return labels, probes, background


def search_passages(client, query, mode, labels):
    start = perf_counter()
    body = find(client, "C1", query, mode=mode, kinds="evidence_passage", limit=LIMIT)
    elapsed = perf_counter() - start
    expected_mode = "text" if mode == "text" else "fuzzy"
    assert expected_mode in body["effective_modes"] and not body["notice"], (query, body["notice"])
    assert body["coverage"]["visible_versions"] == DOCUMENTS
    assert {hit["label"] for hit in body["results"]} <= labels
    return elapsed, body["results"]


def measure(client, labels, probes, background, mode):
    for query, _ in background[:3]:
        search_passages(client, query, mode, labels)
    samples = []
    unrelated = 0
    for (keyword, typo, label, page, word, text), (broad, _) in zip(probes, background, strict=True):
        query = keyword if mode == "text" else typo
        duration, results = search_passages(client, query, mode, labels)
        hit = next((h for h in results[:5] if (h["label"], h["page"]) == (label, page)), None)
        assert hit is not None, (mode, query, [(h["label"], h["page"]) for h in results[:5]])
        if mode == "fuzzy":
            locator = hit["locator"]
            assert hit["match"] == ["similar_spelling"]
            assert hit["quote"] == text[locator["start"]:locator["end"]] == word
            unrelated += len(results) - 1  # Each narrow query has exactly one relevant page.
        samples.append(duration)
        duration, results = search_passages(client, broad, mode, labels)
        assert len(results) == LIMIT, (mode, broad, len(results))
        samples.append(duration)
    p95 = sorted(samples)[ceil(len(samples) * 0.95) - 1]
    return {
        "requests": len(samples),
        "p50_seconds": median(samples),
        "p95_seconds": p95,
        "max_seconds": max(samples),
        **({"unrelated_narrow_hits": unrelated} if mode == "fuzzy" else {}),
    }


def peak_rss_kib():
    try:
        import resource
    except ImportError:
        return None
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak_rss // 1024 if sys.platform == "darwin" else peak_rss


@pytest.mark.skipif(os.environ.get("CASEORG_BENCHMARK_SEARCH") != "1", reason="opt-in 10,000-page benchmark")
@pytest.mark.django_db(transaction=True)
def test_search_volume(monkeypatch, settings):
    user = setup_proceedings(monkeypatch)
    client = client_for(user)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    case = Proceeding.objects.get(code="C1")
    labels, probes, background = corpus(user, case)
    pages = [probe[-1] for samples in probes.values() for probe in samples]
    for label, code in (("EV-8998", "C2"), ("EV-8999", "C1")):
        make_text_source(user, Proceeding.objects.get(code=code), label, pages)
    revoke("EV-8999", "C1")
    assert SourceBlock.objects.filter(run__version__evidence_item__label__in=labels).count() == 10_000
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE extraction_sourceblock")
    started = perf_counter()
    call_command("configure_trigram_search", "--install")
    build_time = perf_counter() - started
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('server_version'), datctype, datlocprovider, "
                       "pg_relation_size('search_passage_trgm'), pg_indexes_size('extraction_sourceblock') "
                       "FROM pg_database WHERE datname = current_database()")
        postgres, lc_ctype, locale_provider, trigram_bytes, indexes_bytes = cursor.fetchone()
    metrics = {
        f"{language}/{mode}": measure(client, labels, probes[language], background[language], mode)
        for language in LANGUAGES for mode in ("text", "fuzzy")
    }
    for label in sorted(labels)[::25]:
        [hit] = find(client, "C1", label, mode="fuzzy", limit=1)["results"]
        assert hit["label"] == label and hit["match"] == ["exact_label"]
    print("M8 search benchmark", json.dumps({
        "pages": DOCUMENTS * PAGES, "documents": DOCUMENTS, "postgres": postgres,
        "lc_ctype": lc_ctype, "locale_provider": locale_provider,
        "trigram_index_seconds": build_time, "trigram_index_bytes": trigram_bytes,
        "passage_indexes_bytes": indexes_bytes, "pytest_peak_rss_kib": peak_rss_kib(), "warm": metrics,
    }, sort_keys=True))
    slow = {key: value["p95_seconds"] for key, value in metrics.items() if value["p95_seconds"] >= 2.0}
    assert not slow, f"Warm p95 exceeded the 2s keyword/similar-spelling target: {slow}"


def build_meaning_index(client, pages):
    started = perf_counter()
    requests = added = 0
    url = "/api/proceedings/C1/search/meaning-index"
    state = {"partial": True}
    while state["partial"]:
        response = client.post(url)
        state = response.json()
        assert response.status_code == 200 and state["available"], state
        assert state["eligible"] == pages and not state["capped"] and state["added"] > 0, state
        requests += 1
        added += state["added"]
        assert state["indexed"] == added <= pages, state
    build_seconds = perf_counter() - started
    assert state["indexed"] == pages, state
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_total_relation_size(%s)", [ChunkEmbedding._meta.db_table])
        (size,) = cursor.fetchone()
    return {
        "requests": requests, "indexed": added, "eligible": state["eligible"],
        "build_seconds": build_seconds, "table_and_indexes_bytes": size,
    }


def measure_meaning(client, labels, probes, background, mode, pages):
    expected_modes = ["exact", "semantic"] if mode == "semantic" else ["exact", "text", "semantic"]

    def request(query):
        start = perf_counter()
        body = find(client, "C1", query, mode=mode, kinds="evidence_passage", limit=LIMIT)
        elapsed = perf_counter() - start
        assert body["effective_modes"] == expected_modes and not body["notice"], (query, body["notice"])
        assert body["coverage"]["visible_versions"] == len(labels)
        assert body["meaning_index"] == {"indexed": pages, "eligible": pages, "partial": False, "capped": False}
        assert {hit["label"] for hit in body["results"]} <= labels
        return elapsed, body

    # First request for this lane after the index build; the model and DB may already be warm.
    first_seconds, _ = request(background[0][0])
    samples = []
    top_five = no_hits = capped = returned = 0
    for (keyword, _, label, page, _, _), (broad, _) in zip(probes, background, strict=True):
        narrow_seconds, narrow = request(keyword)
        wide_seconds, wide = request(broad)
        samples.extend((narrow_seconds, wide_seconds))
        top_five += any((hit["label"], hit["page"]) == (label, page) for hit in narrow["results"][:5])
        no_hits += sum(not body["results"] for body in (narrow, wide))
        capped += sum(body["capped"] for body in (narrow, wide))
        returned += sum(len(body["results"]) for body in (narrow, wide))
    return {
        "first_request_seconds": first_seconds, "warm_requests": len(samples),
        "p50_seconds": median(samples), "p95_seconds": sorted(samples)[ceil(len(samples) * 0.95) - 1],
        "max_seconds": max(samples), "narrow_queries": len(probes), "narrow_target_top_five": top_five,
        "no_hit_responses": no_hits, "capped_responses": capped, "returned_hits": returned,
    }


@pytest.mark.skipif(os.environ.get("CASEORG_BENCHMARK_MEANING") != "1", reason="opt-in local Meaning benchmark")
@pytest.mark.django_db(transaction=True)
def test_meaning_search_volume(monkeypatch, settings):
    user = setup_proceedings(monkeypatch)
    client = client_for(user)
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    model = semantic.configured_model()
    labels, probes, background = corpus(user, Proceeding.objects.get(code="C1"))
    excluded_pages = [probe[-1] for samples in probes.values() for probe in samples]
    for label, code in (("EV-8998", "C2"), ("EV-8999", "C1")):
        make_text_source(user, Proceeding.objects.get(code=code), label, excluded_pages)
    revoke("EV-8999", "C1")
    pages = DOCUMENTS * PAGES
    assert SourceBlock.objects.filter(run__version__evidence_item__label__in=labels).count() == pages
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE extraction_sourceblock")
    index = build_meaning_index(client, pages)
    metrics = {
        f"{language}/{mode}": measure_meaning(client, labels, probes[language], background[language], mode, pages)
        for language in LANGUAGES for mode in ("semantic", "hybrid")
    }
    print("Meaning and Combined search benchmark", json.dumps({
        "pages": pages, "documents": len(labels), "model": model.identity, "index": index,
        "pytest_peak_rss_kib": peak_rss_kib(), "search": metrics,
    }, sort_keys=True))
    slow = {key: row["p95_seconds"] for key, row in metrics.items()
            if key.endswith("/semantic") and row["p95_seconds"] >= 5.0}
    assert not slow, f"Warm p95 exceeded the 5s Meaning target: {slow}"
