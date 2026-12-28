"""Independent synthetic calibration for the BGE-M3 Meaning cosine floor.

Run with the backend Django environment and a pinned local model. These labels
are separate from the API qualification corpus.
"""
import json

import django

# A source passage, two answerable queries, and two unsupported queries about the same topic.
SCENES = (
    ("The clockmaker replaced a worn brass pinion after the wall clock began gaining six minutes per day.",
     "What part did the clockmaker replace?", "시계 수리공이 교체한 부품은 무엇인가요?",
     "Which clockmaker installed a stainless steel spring in the wall clock?", "누가 벽시계에 스테인리스 스프링을 설치했나요?"),
    ("수질 검사원은 우물에서 세균이 확인되자 주민들에게 물을 끓여 마시라고 안내했다.",
     "What precaution did the inspector recommend after finding bacteria?", "우물에서 세균이 나오자 검사원은 어떤 조치를 권했나요?",
     "What chemical did the inspector use to disinfect the well?", "수질 검사원은 우물을 소독하기 위해 어떤 약품을 사용했나요?"),
    ("The archive moved the photographs to cold storage after the humidity sensors detected excess moisture.",
     "Why were the photographs moved to a colder room?", "기록관은 왜 사진을 저온 창고로 옮겼나요?",
     "Which photographs were destroyed by the archive after the flood?", "홍수 이후 기록관이 폐기한 사진은 어떤 것들이었나요?"),
    ("구조대는 산길에서 발목을 다친 등산객을 들것에 실어 대피시켰다.",
     "How did the rescuers evacuate the injured hiker?", "구조대는 발목을 다친 등산객을 어떻게 대피시켰나요?",
     "What route did the helicopter take to the hospital?", "헬리콥터는 어느 경로로 병원까지 이동했나요?"),
    ("The nursery isolated a batch of young maples after finding aphids under the leaves.",
     "What did the nursery do after discovering the insects?", "묘목장에서 진딧물을 발견한 후 취한 조치는 무엇인가요?",
     "Which pesticide did the nursery spray on the maples?", "묘목장에서 단풍나무에 뿌린 살충제는 무엇인가요?"),
    ("재단은 시각장애인 참가자를 위해 안내 책자를 점자로 다시 제작했다.",
     "How did the foundation make the booklet accessible to blind attendees?", "재단이 시각장애인 참가자를 위해 안내 책자를 어떻게 바꿨나요?",
     "What printing company donated audio players to blind attendees?", "어느 인쇄 회사가 시각장애인 참가자에게 음성 재생기를 기부했나요?"),
)
UNRELATED = (
    "Who captained the championship rugby team?", "우승한 럭비팀의 주장은 누구였나요?",
    "When did Saturn's rings first become visible in the telescope?", "망원경으로 토성의 고리를 처음 본 때는 언제인가요?",
    "Which pianist performed the final encore?", "마지막 앙코르를 연주한 피아니스트는 누구인가요?",
)


def main():
    django.setup()
    from caseorg_core.ai.services.embeddings import cosine_similarity
    from caseorg_core.ai.services.local_embeddings import BGE_BATCH
    from caseorg_core.search.semantic import MIN_SCORE, configured_model

    model = configured_model()
    model.check_model()
    sources = model.embed([scene[0] for scene in SCENES])
    probes = [(q, i, "positive") for i, scene in enumerate(SCENES) for q in scene[1:3]]
    probes += [(q, None, "related_no_answer") for scene in SCENES for q in scene[3:]]
    probes += [(q, None, "unrelated_no_answer") for q in UNRELATED]
    vectors = []
    for start in range(0, len(probes), BGE_BATCH):
        vectors.extend(model.embed([query for query, _, _ in probes[start:start + BGE_BATCH]]))
    scores = {"positive": [], "related_no_answer": [], "unrelated_no_answer": []}
    for (_, expected, group), vector in zip(probes, vectors, strict=True):
        similarities = [cosine_similarity(vector, source) for source in sources]
        scores[group].append(max(similarities) if expected is None else similarities[expected])
    thresholds = sorted({0.32, 0.43, 0.45, 0.47, 0.55, MIN_SCORE})
    print(json.dumps({
        "model": model.identity,
        "passages": len(sources),
        "counts": {kind: len(values) for kind, values in scores.items()},
        "score_range": {kind: [min(values), max(values)] for kind, values in scores.items()},
        "at_or_above_floor": {
            floor: {kind: sum(score >= floor for score in values) for kind, values in scores.items()}
            for floor in thresholds
        },
    }, indent=2))


if __name__ == "__main__":
    main()
