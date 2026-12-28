"""The first real sentence of a message in the correspondence list: the sender's own words, never quoted text, and
only from versions the case may read. Synthetic text only."""

from email.message import EmailMessage as Mail

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.correspondence.parsers.eml import segment_text
from caseorg_core.correspondence.services.first_line import FORWARDED, LONGEST, first_line
from caseorg_core.documents.models import EvidenceItem

from .test_mail import ingest, message
from .test_version_scope import MAIL, _keep_another_version

BANNER = ("CAUTION: This email originated from outside of the organization. Do not click links or open attachments\n"
          "unless you recognize the sender and know the content is safe.\n\n")


def own(text):
    """What the import keeps as the sender's own words."""
    return [text[a:b] for segment, a, b in segment_text(text) if segment == "body"]


@pytest.mark.parametrize("text, expected", [
    ("Dear Jordan,\n\nWe attach the request log. Please read it.\n\nRegards,\nApprovals Desk", "We attach the request log."),
    ("Hi Jordan\nCould you send me the drawings\nyou gave the contractor? Thanks", "Could you send me the drawings you gave the contractor?"),
    ("Good morning! The visit is on Friday.", "The visit is on Friday."),
    ("Hi Jordan, could you call me?", "Hi Jordan, could you call me?"),
    ("Mr. Lee called at 9 a.m. today. He was upset.", "Mr. Lee called at 9 a.m. today."),
    (BANNER + "Dear Jordan,\nThank you, noted.", "Thank you, noted."),
    ("[EXTERNAL] The memo was meant for the contractor only.", "The memo was meant for the contractor only."),
    ("EXTERNAL EMAIL\n______\nThe sill detail is revised", "The sill detail is revised"),
    ("Warning: the balcony is not safe.", "Warning: the balcony is not safe."),
    ("안녕하세요.\n\n요청하신 서류를 첨부합니다. 감사합니다.", "요청하신 서류를 첨부합니다."),
    ("안녕하세요, 박민지입니다. 도면을 보내 주시겠어요?", "도면을 보내 주시겠어요?"),
    ("이 과장님,\n현장 사진입니다.", "현장 사진입니다."),
    ("Dear Jordan,\n\nSent from my iPhone", "Dear Jordan,"),
    ("Sent from my iPhone", ""),
    ("", ""),
    ("👍", "👍"),
])
def test_the_first_sentence_the_sender_wrote(text, expected):
    assert first_line(own(text)) == expected


@pytest.mark.parametrize("quoted", [
    "On 3 May 2024, Dana Example wrote:\n> The contract is void.",
    "-----Original Message-----\nFrom: Dana Example\nThe contract is void.",
    "----- 원본 메시지 -----\n보낸 사람: 이수진\nThe contract is void.",
    "Begin forwarded message:\n\nSubject: Contract\nThe contract is void.",
    "2024년 5월 3일 (금) 오후 2:10, 이수진 <s@example.invalid>님이 작성:\nThe contract is void.",
])
def test_another_persons_words_are_never_shown_as_the_senders(quoted):
    assert first_line(own(f"Thanks for this.\n\n{quoted}")) == "Thanks for this."
    assert first_line(own(f"Hi Jordan,\n\n{quoted}")) == "Hi Jordan,"
    assert first_line(own(quoted)) == ""


def test_an_answer_under_the_quoted_text_is_found():
    assert first_line(own("On 3 May 2024, Dana wrote:\n> Is it void?\n\nNo, it is not.\n")) == "No, it is not."


def test_a_long_sentence_is_cut_at_a_word():
    line = first_line(["word " * 100])
    assert len(line) <= LONGEST and line.endswith("word…")


def mail(subject, body):
    m = Mail()
    m["From"], m["To"], m["Subject"] = "sender@example.invalid", "me@example.invalid", subject
    m["Date"] = "Fri, 10 May 2024 10:00:00 +0000"
    m.set_content(body)
    return m.as_bytes()


def lines(client, **params):
    return {r["label"]: r["first_line"] for r in client.get(MAIL, params).json()["results"]}


@pytest.mark.django_db
def test_the_list_says_it_for_each_message(user, client):
    said = ingest(user, mail("Site visit", "Dear Jordan,\n\nThe visit is on Friday.\n")).label
    forward = ingest(user, mail("Fwd: Invoice", "-----Forwarded message-----\nFrom: Dana\nPay me now.\n")).label
    reply = ingest(user, mail("Re: Invoice", "On 3 May 2024, Dana wrote:\n> Pay me now.\n")).label
    blocked = ingest(user, mail("Fwd: Locked", "Hidden words.\n")).label
    msg = message(blocked)
    msg.parse_status = "blocked"
    msg.save(update_fields=["parse_status"])
    msg.native_version.extraction_runs.all().delete()
    got = lines(client)
    assert [got[x] for x in (said, forward, reply, blocked)] == ["The visit is on Friday.", FORWARDED, "", ""]


@pytest.mark.django_db
def test_a_message_the_case_may_not_read_shows_nothing(user, client):
    label = ingest(user, mail("Site visit", "The secret is out.\n")).label
    _keep_another_version(user, message(label).native_version)
    response = client.get(MAIL)
    assert b"The secret is out" not in response.content
    assert label not in {r["label"] for r in response.json()["results"]}


@pytest.mark.django_db
def test_the_number_of_queries_does_not_grow_with_the_list(user, client):
    def count():
        with CaptureQueriesContext(connection) as queries:
            assert client.get(MAIL).status_code == 200
        return len(queries)

    for n in range(2):
        ingest(user, mail(f"Note {n}", f"Line {n}.\n"))
    count()  # anything kept after the first read
    before = count()
    for n in range(2, 6):
        ingest(user, mail(f"Note {n}", f"Line {n}.\n"))
    assert count() == before
    assert EvidenceItem.objects.filter(area="correspondence").count() >= 6
