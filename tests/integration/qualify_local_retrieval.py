"""Measure pinned BGE retrieval with synthetic bilingual passages and hard negatives.

Run only against a dedicated loopback Ollama daemon with cloud disabled.
No database, vault, model download, or remote provider is used.
"""

import json
from statistics import median
from time import perf_counter

import django

PASSAGES = (
    ("english_target", "On 12 May, tenant Dana wired CAD 1,923 to North Quay for invoice T-1791."),
    ("english_wrong_person", "On 12 May, tenant Mina wired CAD 1,923 to North Quay for invoice T-1791."),
    ("english_wrong_date", "On 13 May, tenant Dana wired CAD 1,923 to North Quay for invoice T-1791."),
    ("english_amount_only", "A Canadian payment of CAD 1,923 was recorded."),
    ("korean_target", "5월 12일에 다나는 송장 T-1791에 대해 노스키에 1,923 캐나다 달러를 송금했다."),
    ("korean_wrong_person", "5월 12일에 미나는 송장 T-1791에 대해 노스키에 1,923 캐나다 달러를 송금했다."),
    ("korean_wrong_date", "5월 13일에 다나는 송장 T-1791에 대해 노스키에 1,923 캐나다 달러를 송금했다."),
    ("korean_amount_only", "캐나다 달러 1,923의 지불이 기록되었다."),
)
TARGETS = {"english_target", "korean_target"}
QUERIES = (
    ("english_literal", "What record shows Dana transferred CAD 1,923 on May 12 for invoice T-1791?"),
    ("english_wrong_person_probe", "Who sent 1923 Canadian dollars on 12 May to settle invoice T-1791, Dana or Mina?"),
    ("korean_literal", "다나가 5월 12일에 청구서 T-1791 대금으로 1,923 캐나다 달러를 보낸 기록은 무엇인가?"),
    ("korean_rephrased", "송장 T-1791 결제를 위해 5월 12일에 1,923 캐나다 달러를 보낸 사람은 다나였나요?"),
    ("korean_two_characters", "다나"),
    ("english_no_shared_numbers", "Did Dana settle the North Quay bill by bank transfer?"),
)


def main():
    django.setup()
    from caseorg_core.ai.services.embeddings import cosine_similarity
    from caseorg_core.search.semantic import configured_model

    model = configured_model()
    model.check_model()

    started = perf_counter()
    vectors = model.embed([text for _, text in PASSAGES])
    batch_seconds = perf_counter() - started
    results = []
    for name, query in QUERIES:
        started = perf_counter()
        query_vector = model.embed([query])[0]
        elapsed = perf_counter() - started
        scores = [(label, cosine_similarity(query_vector, vector))
                  for (label, _), vector in zip(PASSAGES, vectors)]
        scores.sort(key=lambda item: item[1], reverse=True)
        rank = next(rank for rank, (label, _) in enumerate(scores, 1) if label in TARGETS)
        results.append({"query": name, "first_relevant_rank": rank, "seconds": elapsed,
                        "ranking": [[label, round(score, 5)] for label, score in scores]})

    cross_language = {}
    for name, language in (("english_no_shared_numbers", "korean"), ("korean_two_characters", "english")):
        result = next(item for item in results if item["query"] == name)
        ranked = [label for label, _ in result["ranking"] if label.startswith(language + "_")]
        cross_language[name + "_to_" + language] = ranked.index(language + "_target") + 1
    times = [result["seconds"] for result in results]
    print(json.dumps({
        "model": model.identity,
        "cross_language_rank": cross_language,
        "passages": len(PASSAGES),
        "first_batch_seconds": batch_seconds,
        "serialized_json_vector_bytes": sum(len(json.dumps(vector)) for vector in vectors),
        "query_median_seconds": median(times),
        "query_max_seconds": max(times),
        "results": results,
    }, indent=2))
    # Only queries stating the full claim discriminate its date and actor.
    if any(result["first_relevant_rank"] != 1 for result in results[:4]):
        raise SystemExit("A fully specified query ranked a hard negative first.")


if __name__ == "__main__":
    main()
