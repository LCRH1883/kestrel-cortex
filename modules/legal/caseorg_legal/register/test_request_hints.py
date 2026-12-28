"""The wording rule on its own: whose words it reads, and what it lets pass. How often it is right is measured by
``tests/integration/qualify_request_hints.py``."""

import pytest

from caseorg_legal.register import request_hints
from caseorg_legal.register.request_hints import asks, hint


@pytest.mark.parametrize("text", [
    "Could you send me the signed report?", "Please remove the scaffolding.", "Corrections to me by Wednesday, please.",
    "I still have not received the drawings.", "서명된 보고서를 보내 주세요.", "현장 방문은 언제 가능하신가요?", "검토 후 회신 부탁드립니다.",
])
def test_it_points_at_a_request(text):
    assert asks([text]) == text


@pytest.mark.parametrize("text", [
    "Please find attached the receipt.", "Let me know if you have any questions.", "Please do not reply to this email.",
    "Review of the drawings is complete.", "The judge asked whether the notice was served.", "Questions? Visit our help centre.",
    "Read our guide. Do you have the right sealant?\n\nUnsubscribe",
    "All done.\n\nIf you are not the intended recipient, please delete this email.",
    "자료 보내 주셔서 감사합니다.", "궁금한 점이 있으시면 언제든지 연락 주세요.", "회신하지 마세요.", "즐거운 연휴 보내시기 바랍니다.",
])
def test_set_phrases_ask_for_nothing(text):
    assert asks([text]) == ""


def test_it_gives_the_sentence_and_reads_only_the_senders_own_words():
    assert asks(["Hi Jordan,\n\nThanks for the photos. Could you send the\noriginals as well?"]) == "Could you send the originals as well?"
    assert asks(["Agreed.\n\nFrom: Dana Example\nPlease send the invoice."]) == ""
    assert asks([]) == ""


def test_a_language_speaks_only_when_it_is_switched_on(monkeypatch):
    english, korean = ["Please send the report."], ["보고서를 보내 주세요."]
    monkeypatch.setattr(request_hints, "ON", frozenset())
    assert hint(english) == hint(korean) == ""
    monkeypatch.setattr(request_hints, "ON", frozenset({"en"}))
    assert hint(english) and not hint(korean)
