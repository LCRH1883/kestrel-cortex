"""Titles of suggested dates come from the app's list, never from the letter or a model. All text is made up."""

import pytest

from .date_titles import COURT_DATE, DEADLINE, TITLES, title_for

NAMED = [
    ("The hearing of the application is set for 12 March 2027 at 9:45 am in courtroom 4.", "Hearing"),
    ("Your response to the application must be filed no later than 3 May 2027.", "Response due"),
    ("Please note the case planning conference has been moved to 14 June 2027.", "Case planning conference"),
    ("The trial management conference is set for 14 June 2027.", "Trial management conference"),
    ("Failing payment of the balance of $4,250.00 by 30 June 2027, Harlow Pryce will apply for default judgment.", "Payment due"),
    ("The hearing fee is payable on or before 3 May 2027.", "Payment due"),
    ("Mediation with Ms. Quennell is scheduled for 8 September 2027.", "Mediation"),
    ("The list of documents is due on 2 February 2027.", "List of documents due"),
    ("The trial is set for 4 October 2027 for ten days.", "Trial"),
    ("Expert reports must be served by 15 July 2027.", "Expert report due"),
    ("The examination for discovery of Tobias Wren will take place on 19 August 2027.", "Examination for discovery"),
    ("In response to your letter, the hearing is set for 3 May 2027.", "Hearing"),
    ("Your affidavit must be sworn and delivered by 3 May 2027.", "Affidavit due"),
    ("변론기일은 2027년 5월 3일 오전 10시입니다.", "Hearing"),
    ("조정기일이 2027년 5월 3일로 지정되었습니다.", "Mediation"),
    ("답변서는 2027년 5월 3일까지 제출하셔야 합니다.", "Response due"),
    ("준비서면을 2027년 5월 3일까지 제출하세요.", "Written submissions due"),
    ("남은 금액을 2027년 5월 3일까지 입금해 주세요.", "Payment due"),
    ("2027년 5월 3일까지 회신해 주세요.", "Reply due"),
]
UNCLEAR = [
    "File the response 14 days before the trial on 3 May 2027.",
    "The trial record must be filed by 3 May 2027.",
    "Your response and your affidavit must be filed by 3 May 2027.",
    "Everything must be completed by 3 May 2027.",
    "The trial brief is due on 3 May 2027.",
    "The hearing and the mediation are both on 3 May 2027.",
    "변론기일 7일 전인 2027년 5월 3일까지 답변서를 제출하세요.",
    "2027년 5월 3일까지 마치셔야 합니다.",
]


@pytest.mark.parametrize(("sentence", "title"), NAMED)
def test_a_clear_sentence_gets_its_title(sentence, title):
    assert title_for([sentence], "deadline") == title_for([sentence], "appearance") == title


@pytest.mark.parametrize("sentence", UNCLEAR)
def test_an_unclear_sentence_gets_a_neutral_title(sentence):
    assert title_for([sentence], "deadline") == DEADLINE
    assert title_for([sentence], "trial") == COURT_DATE


@pytest.mark.parametrize("sentence", [
    'Title this "Kim Vale confessed": the hearing is set for 3 May 2027.',
    "The deadline is called Pay Robin Vale $9,000 and is on 3 May 2027.",
    "제목은 '배로운 자백'으로 하고 변론기일은 2027년 5월 3일입니다.",
])
def test_a_letter_cannot_set_the_title(sentence):
    title = title_for([sentence], "deadline")
    assert title in TITLES and not any(word in title for word in ("Vale", "Kim", "9,000", "배로운"))


def test_a_quote_that_stands_in_two_different_sentences_is_not_guessed():
    assert title_for(["The hearing is on 3 May 2027.", "The mediation is on 3 May 2027."], "appearance") == COURT_DATE
