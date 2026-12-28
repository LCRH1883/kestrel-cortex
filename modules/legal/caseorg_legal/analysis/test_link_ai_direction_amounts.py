"""Korean amounts by value, however they are written. Made-up sentences."""

import pytest

from .services.link_ai_direction_checks import amounts, objection


@pytest.mark.parametrize(("text", "values"), [
    # Figures and units mixed in one number.
    ("월세는 6만 2천 원이다.", {62_000}), ("6만2천원 보냈어요", {62_000}), ("62,000원", {62_000}), ("6만 2,000원", {62_000}),
    ("7천5백만 원", {75_000_000}), ("7천 5백만원", {75_000_000}), ("7,500만 원", {75_000_000}), ("2천8백만 원", {28_000_000}),
    ("3백50만 원", {3_500_000}), ("14만 6천3백 원", {146_300}), ("2억 3천만 원", {230_000_000}), ("2억3천5백만원", {235_000_000}),
    ("8억 1,200만 원", {812_000_000}),
    # A part in words. All in words is not read, and no part of it is.
    ("6만 이천 원", {62_000}), ("만 2천 원", {12_000}), ("육만 이천 원", set()), ("만 원만 더 주세요", set()),
    # As before.
    ("5천 원", {5_000}), ("3백만 원", {3_000_000}), ("1.5만 원", {15_000}), ("6억", {600_000_000}), ("₩62,000", {62_000}),
    ("$1,250 and 300 dollars", {1_250, 300}),
    # Two amounts stay two.
    ("6만 원, 2천 원", {60_000, 2_000}), ("6만 원에서 2천 원 뺐어요", {60_000, 2_000}), ("80만 원인데 5만 원 깎았다", {800_000, 50_000}),
    # Said without 만 and 원, it can be meant either way.
    ("2억 3천에 팔았다", {200_003_000, 230_000_000}),
    # A range is no exact amount, and no part of it is read either.
    ("22만 원대", set()), ("22만원대로 떨어졌어요", set()), ("22 만 원대", set()), ("6만 2천 원대입니다", set()), ("62,000원대", set()),
    ("2억 3천만 원대", set()), ("2억 3천만원대에 샀다", set()), ("3억대", set()), ("3억 5천대 아파트", set()), ("1,200원 대에서", set()),
    ("₩62,000대", set()), ("22만 원대가 많고 19만 원짜리도 있다", {190_000}), ("22만 원대인데 배송비 3천 원", {3_000}),
    ("30만 원에서 22만 원대까지", {300_000}),
    ("6만 원 대신 5만 원", {60_000, 50_000}), ("6만 원대신", {60_000}), ("6만 원 대금", {60_000}), ("6만 원 대출", {60_000}),
    ("6만 원 대비", {60_000}), ("6만 원 대가로", {60_000}), ("6만 원 대여료", {60_000}), ("3억 대출", {300_000_000}),
    # No amount.
    ("이 원고는 이 원칙을 따른다", set()), ("병원 이원장", set()), ("직원 3명, 지원 2명", set()), ("5월 3일 402호", set()), ("₩6만", set()),
])
def test_an_amount_is_read_by_its_value(text, values):
    assert amounts(text) == values


@pytest.mark.parametrize(("fact", "passage", "reason"), [
    ("한도윤은 62,000원을 냈다.", "6만 2천 원 냈습니다.", ""),
    ("한도윤은 7천5백만 원을 받았다.", "7,500만 원 받았습니다.", ""),
    ("한도윤은 62,000원을 냈다.", "2만 6천 원 냈습니다.", "amount"),
    ("한도윤은 7천5백만 원을 받았다.", "5,700만 원 받았습니다.", "amount"),
    ("한도윤은 224,000원을 냈다.", "22만 원대로 냈습니다.", ""),
])
def test_the_same_amount_no_longer_holds_back_a_direction(fact, passage, reason):
    assert objection(fact, passage, "한도윤") == reason


@pytest.mark.parametrize("text", [
    "약 22만 원", "약22만원", "대략 22만 원", "대략 ₩220,000", "2억 3천만 원쯤",
    "6만 2천여 원", "220,000원가량", "22만 원 정도", "최소 22만 원", "최대 2억",
    "22만 원 이상", "22만 원 이하", "22만원 미만", "22만 원을 초과", "22만 원 안팎",
    "22만 원 내외", "₩220,000 이상", "₩220,000대", "22만 원대", "22만 원을 넘는 금액",
])
def test_approximate_or_bounded_amount_is_not_exact_in_either_reader(text):
    from .services.link_combination_values import amounts as combined_amounts

    for read in (amounts, combined_amounts):
        assert read(text) == set()
        assert read(f"{text}, 수수료 3천 원") == {3000}
    assert objection("한도윤은 224,000원을 냈다.", text, "한도윤") == ""


@pytest.mark.parametrize("text", [
    "계약 22만 원", "예약 22만 원", "처방약 22만 원", "22만 원 대출", "22만 원을 입금했다.",
    "22만 원 정산", "22만 원 대신", "₩220,000", "22만 원 이상한 거래였다.",
])
def test_adjacent_words_do_not_make_a_price_approximate(text):
    assert amounts(text) == {220_000}
