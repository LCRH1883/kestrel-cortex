"""How amounts, references and days are read from a passage, and what is looked for in a fact. No database."""

from datetime import date

from .services.link_combination_cover import covers, labels, share
from .services.link_combination_fact import Turn, search_fact
from .services.link_combination_values import amounts, dates, identifiers, says_amount


def test_written_values():
    assert amounts("합계 4,180,000원") == amounts("418만 원") == {4_180_000}
    assert amounts("7억 1,500만 원") == {715_000_000}
    assert amounts("보증금 6만 2천 원") == amounts("62,000원") == {62_000} and amounts("2천만 원, 계좌 끝자리 5519") == {20_000_000, 5519}
    assert says_amount(20_000_000, "2,000만 원 보냈습니다") and not amounts("22만 원대")
    assert amounts("Order AS-552 of 2026-03-02, total $4,180.00") == {4180}
    assert says_amount(3_000_000, "마지막 가격 300이요") and not says_amount(3_000_000, "300명이요")
    assert identifiers("AS-552는") == {"AS-552"} and identifiers("AS-525") != identifiers("AS-552")
    assert dates("2026년 2월 11일부터 16일까지") == [(date(2026, 2, 11), date(2026, 2, 16))]
    assert dates("February 11 to February 16, 2026") == [(date(2026, 2, 11), date(2026, 2, 16))]
    assert not dates("February 11") and dates("by the 15th", date(2026, 2, 11)) == [(date(2026, 2, 15), date(2026, 2, 15))]
    assert dates("January 3", date(2025, 12, 28)) == [(date(2026, 1, 3), date(2026, 1, 3))]
    assert identifiers("lot L-71") != identifiers("lot L-77") and identifiers("12 Fern Close") == {"12 FERN CLOSE"}
    assert not identifiers("합의금으로 500만 원") and amounts("합의금으로 500만 원") == {5_000_000}
    assert dates("from May 1, 2026 to July 1, 2026") == [(date(2026, 5, 1), date(2026, 7, 1))]


def test_the_parts_of_a_fact_that_are_looked_for():
    fact = search_fact("Aster Supply was paid $4,180 for order AS-552.")
    invoice = Turn("1", 0, "Aster Supply", date(2026, 3, 2), "Invoice for order AS-552. Total due: $4,180.00.")
    held = covers(fact.needs, invoice)
    assert {"4,180", "AS-552", "Aster Supply"} <= {need.label for need in held}
    assert 0.5 < share(held, fact.needs) < 1 and "4,180" in labels(held)
    assert not covers(fact.needs, Turn("1", 1, "Omar Reyes", None, "See you on Friday."))
    assert search_fact("Did Dana buy the boat?") is None and search_fact("word " * 100) is None


def test_a_mixed_korean_amount_is_one_thing_to_look_for():
    fact = search_fact("한도윤은 보증금 7천5백만 원을 냈다.")
    assert [need.label for need in fact.needs if need.kind == "amount"] == ["75,000,000"]
    assert not [need.label for need in fact.needs if need.kind == "word" and any(c.isdigit() or c == "원" for c in need.label)]
    assert "75,000,000" in {n.label for n in covers(fact.needs, Turn("1", 0, "한도윤", None, "보증금 7,500만 원 보냈습니다."))}
    assert "75,000,000" not in {n.label for n in covers(fact.needs, Turn("1", 0, "한도윤", None, "보증금 5,700만 원 보냈습니다."))}


def test_korean_author_survives_a_topic_particle_without_matching_a_name_prefix():
    for writer, other, topic in [("하루물류", "하루상사", "하루물류는"), ("별하람", "별하진", "별하람은")]:
        fact = search_fact(f"운송 업체 {topic} 배송을 거절했다.")
        exact = Turn("1", 1, writer, None, "네, 맞습니다.")
        different = Turn("1", 1, other, None, exact.text)
        assert writer in {n.label for n in covers(fact.needs, exact)}
        assert writer not in {n.label for n in covers(fact.needs, different)}
