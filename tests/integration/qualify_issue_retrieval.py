"""Offline synthetic experiment. No case data, persistent index, tool calls or model downloads.

Each family has a statement, an intention, a denial and a request in both
languages. Keep both translations and all related passages together. The
reviewed training labels are fixture truth, never inferred from a rejection.
"""
import json
import random
from collections import defaultdict
from statistics import mean, median, quantiles
from time import perf_counter

import django

NAMES = (("Dana", "다나"), ("Mina", "미나"), ("Jisu", "지수"), ("Arin", "아린"),
         ("Juno", "주노"), ("Yuri", "유리"), ("Sora", "소라"), ("Junho", "준호"))
PROJECTS = (("River", "강"), ("Star", "별"), ("Lake", "호수"), ("Forest", "숲"), ("Garden", "정원"))
TRAIN = len(NAMES)


def corpus():
    pairs = [(name, project) for project in PROJECTS for name in NAMES]
    passages, questions = [], []
    for family, ((person, korean), (project, label)) in enumerate(pairs):
        versions = [
            [f"{person} confirmed receiving the {project} project transfer.",
             f"{person} expects the {project} project transfer next week.",
             f"{person} denied receiving the {project} project transfer.",
             f"{person} requested proof of the {project} project transfer."],
            [f"{korean} 님은 {label} 프로젝트 대금 입금을 확인했습니다.",
             f"{korean} 님은 다음 주에 {label} 프로젝트 대금이 입금될 것으로 예상합니다.",
             f"{korean} 님은 {label} 프로젝트 대금이 입금되지 않았다고 밝혔습니다.",
             f"{korean} 님은 {label} 프로젝트 대금 송금 증빙을 요청했습니다."],
        ]
        for language, lines in enumerate(versions):
            for kind, text in enumerate(lines):
                passages.append((family, language, kind, text))
        if family >= TRAIN:
            questions.extend([
                (family, 0, person, project, f"Did {person} acknowledge receipt of funds for {project}?"),
                (family, 1, korean, label, f"{korean} 님이 {label} 사업 자금을 받았다고 확인했나요?"),
            ])
    for person, korean in NAMES:
        questions.extend([
            (None, 0, person, "Moon", f"Did {person} acknowledge receipt of funds for Moon?"),
            (None, 1, korean, "달", f"{korean} 님이 달 사업 자금을 받았다고 확인했나요?"),
        ])
    random.Random(1709).shuffle(passages)
    return passages, questions


def main():
    django.setup()
    from caseorg_core.ai.services.embeddings import cosine_similarity
    from caseorg_core.search.advanced import combine
    from caseorg_core.search.semantic import configured_model
    from caseorg_core.search.service import literal_pattern

    model = configured_model()
    model.check_model()
    passages, questions = corpus()
    start = perf_counter()
    vectors = []
    for i in range(0, len(passages), 8):
        vectors.extend(model.embed([p[-1] for p in passages[i:i + 8]]))
    build_seconds = perf_counter() - start
    # One issue, confirmed receipt. Fit on the first project only. Use the
    # difference of class centroids as a linear ranking feature, not a probability.
    margin = {}
    for lang in range(2):
        def centroid(positive):
            rows = [vectors[i] for i, (family, language, kind, _) in enumerate(passages)
                    if family < TRAIN and language == lang and (kind == 0) == positive]
            return [mean(column) for column in zip(*rows, strict=True)]

        pos, neg = centroid(True), centroid(False)
        for i, (family, language, _, _) in enumerate(passages):
            if family >= TRAIN and language == lang:
                margin[i] = cosine_similarity(pos, vectors[i]) - cosine_similarity(neg, vectors[i])

    def hit(i, method):
        return {"key": str(i), "match": [method]}

    results = defaultdict(lambda: defaultdict(list))
    timings = []
    for family, language, name, project, query in questions:
        start = perf_counter()
        vector = model.embed([query])[0]
        timings.append(perf_counter() - start)
        terms = [literal_pattern(word) for word in (name, project)]
        for target in (0, 1):
            group = ("en", "ko")[language] + "_to_" + ("en", "ko")[target]
            pool = [i for i in margin if passages[i][1] == target]
            literal = [hit(i, "literal") for i in pool if all(term.search(passages[i][-1]) for term in terms)]
            scores = {i: cosine_similarity(vector, vectors[i]) for i in pool}
            semantic = [hit(i, "meaning") for i in sorted(pool, key=scores.get, reverse=True)[:20]]
            hybrid = combine(literal, semantic)
            ranked = sorted(hybrid, key=lambda row: scores[int(row["key"])] + margin[int(row["key"])], reverse=True)
            for mode, rows in (("literal", literal), ("meaning", semantic), ("fusion", hybrid), ("issue", ranked)):
                if family is None:
                    results[group][mode + "_negative_returned"].append(int(bool(rows)))
                    continue
                ids = [int(row["key"]) for row in rows]
                expected, = [i for i in pool if passages[i][:3] == (family, target, 0)]
                for k in (1, 10):
                    results[group][mode + "_at_" + str(k)].append(int(expected in ids[:k]))
    print(json.dumps({
        "model": model.identity, "train": len(passages) - len(margin), "held_out": len(margin),
        "questions": len(questions), "unknown": sum(q[0] is None for q in questions),
        "index_seconds": build_seconds, "vector_bytes_json": len(json.dumps(vectors)),
        "embed_p50": median(timings), "embed_p95": quantiles(timings, n=20)[18],
        "counts": {g: {k: [sum(v), len(v)] for k, v in values.items()} for g, values in results.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
