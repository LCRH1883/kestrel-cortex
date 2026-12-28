"""Compare Korean object descriptions without rewriting the cited passages."""

import re

# Preserve compound prefixes. A passenger manifest and a staff roster are
# different even if both end in a synonym for "list".
_NOUNS = (
    ("명단", "명부", "목록", "리스트"),
    ("안내문", "안내장", "안내글"),
    ("동영상", "영상물", "비디오"),
    ("메일", "이메일", "전자우편"),
    ("홈페이지", "누리집"), ("사본", "복사본"),
    ("신청서", "신청양식", "신청서식"),
    ("책자", "소책자", "팸플릿", "팜플렛"),
    ("출입증", "출입카드"), ("영수증", "영수증서"),
    ("휴대전화", "휴대폰", "핸드폰"),
    ("차량", "자동차"), ("자전거", "자전차"),
    ("대여품", "대여물품"), ("장비", "기기"),
    ("문건", "문서"), ("책", "도서"), ("제품", "상품"),
    ("견적서", "견적문서"), ("기록부", "대장", "장부"),
    ("비용", "경비"), ("명세", "내역"),
)
_ALIASES = {word: group[0] for group in _NOUNS for word in group}
_ENDING = re.compile(r"(" + "|".join(sorted(_ALIASES, key=len, reverse=True)) + r")$")
_VERSION = re.compile(r"최종본|최종안|확정본|수정본|보정본|초안|초고|원본|원문|사본|복사본|부본|구판|신판|개정판")
_VERSIONS = {"최종안": "최종본", "확정본": "최종본", "초고": "초안", "복사본": "사본", "부본": "사본"}
_PARTICLE = re.compile(r"(?:에게|으로|에서|에는|에도|까지|만|에|의|을|를|은|는|이|가|도)$")


def canonical(noun):
    return _ENDING.sub(lambda m: _ALIASES[m[0]], noun)


def _objects(text):
    for token in re.findall(r"[가-힣0-9A-Za-z]+", text):
        word = token if _ENDING.search(token) else _PARTICLE.sub("", token)
        if _ENDING.search(word):
            yield canonical(word), word


def alternatives(required, observed):
    """Return just the original word pairs, never a claim that the objects match."""
    left, right = dict(_objects(required)), dict(_objects(observed))
    return [(word, right[key]) for key, word in left.items() if key in right and word != right[key]]


def object_conflict(required, observed):
    def versions(text):
        return {_VERSIONS.get(m, m) for m in _VERSION.findall(text)}
    left, right = versions(required), versions(observed)
    if re.search(r"최종(?:본|안|\s*회의록)|개정|수정본", required) and re.search(r"초안|초고|수정 전|고치기 전", observed):
        return True
    if "원본" in required and re.search(r"복제본|보정이 끝난|수정된", observed):
        return True
    return bool(left and right and left != right) or roster_conflict(required, observed)


_ROSTER = re.compile(r"(승객|승선객|탑승객|직원|교직원|참가자|신청자|수상자|후보자|대기자|회원|비회원)\s*(?:명단|명부|목록|리스트)")
_PERSON = {"탑승객": "승객", "승선객": "승객"}


def roster_conflict(required, observed):
    def members(text):
        return {_PERSON.get(word, word) for word in _ROSTER.findall(text)}
    left, right = members(required), members(observed)
    return bool(left and right and left != right)


_VIDEO = re.compile(r"동영상|영상|비디오|녹화물")
_AUDIO_ONLY = re.compile(r"(?:음성|오디오|음원|소리|녹음)(?:\s*파일)?(?:만|뿐|만을|만이)")
_AUDIO = re.compile(r"음성|오디오|음원|녹음")


def incompatible_medium(fact, text):
    """A sound-only upload cannot establish publication of the video."""
    if _VIDEO.search(fact) and _AUDIO_ONLY.search(text):
        return True
    return bool(_AUDIO.search(fact) and re.search(r"무음\s*(?:영상|동영상|비디오)만", text))
