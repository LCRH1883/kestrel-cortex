"""The checks that compare the words of a waiting evidence link with its fact. Made-up people and text."""

from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.chats.models import ChatMessage
from caseorg_core.correspondence.models import CorrespondenceParticipant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse

from .models import FactualProposition, LinkBasis
from .services import suggestion_checks
from .services import suggestion_link_checks as checks
from .test_evidence_matching import _search, receipt_case  # noqa: F401
from .test_link_ai_advice import _chat_suggestion, _set_fact

SHIPPED = checks.OFF


@pytest.fixture(autouse=True)
def _every_check_on(monkeypatch):
    monkeypatch.setattr(checks, "OFF", frozenset())


def _found(fact, passage, writer="Robin Vale"):
    return [r.check.code for r in checks.checks(fact, passage, writer) if r.check]


@pytest.mark.parametrize(("fact", "passage", "codes"), [
    # A reference, an amount, an address: another one, the same in another form, both, or none.
    ("Robin Vale filed form AB-311.", "I filed AB-312.", ["reference"]),
    ("Robin Vale filed form AB-311.", "I filed AB 311.", []),
    ("Robin Vale filed form AB-311.", "I filed AB-311 and AB-312.", []),
    ("Robin Vale filed form AB-311.", "I filed the form.", []),
    ("한도윤은 AB-311 양식을 제출했다.", "AB-312 제출했습니다.", ["reference"]),
    ("Robin Vale paid $1,250.", "I paid $125.", ["amount"]),
    ("Robin Vale paid $1,250.", "I paid $1,250.00.", []),
    ("Robin Vale was overcharged by $40.", "I agreed to $600 and the bill was $640.", []),  # the difference
    ("한도윤은 50만 원을 냈다.", "5만 원 냈습니다.", ["amount"]),
    ("한도윤은 50만 원을 냈다.", "500,000원 냈습니다.", []),
    ("Robin Vale lives in Unit 12.", "I live in Unit 21.", ["place"]),
    ("Robin Vale lives in Unit 12.", "I live in Unit 12, not Unit 21.", []),
    ("한도윤은 402호에 산다.", "저는 204호에 삽니다.", ["place"]),
    # Full dates only.
    ("Robin Vale left on 3 May 2024.", "I left on May 4, 2024.", ["date_differs"]),
    ("Robin Vale left on 3 May 2024.", "I left on 2024-05-03.", []),
    ("Robin Vale left on 3 May 2024.", "I left on 4 May.", []),
    ("Robin Vale left on 3 May 2024.", "I left on 04/05/2024.", []),  # two ways to read it
    ("한도윤은 2024년 5월 3일에 떠났다.", "2024년 5월 4일에 떠났습니다.", ["date_differs"]),
    # A question, not a question after a statement, and not a statement with a question mark.
    ("Robin Vale sent the keys.", "Hi Robin. Did you send the keys?", ["question"]),
    ("Robin Vale sent the keys.", "I sent the keys to you yesterday. Did they arrive?", []),
    ("Robin Vale sent the keys.", "I sent the keys, didn't I?", []),
    ("한도윤은 열쇠를 보냈다.", "열쇠 보내셨나요?", ["question"]),
    ("한도윤은 열쇠를 보냈다.", "열쇠 보냈는데?", []),
    # The rule about "on time" and reported words hold back a direction only: nothing is said of them.
    ("Robin Vale paid the rent on time.", "I paid the rent.", []),
    ("한도윤은 월세를 제때 냈다.", "월세 냈습니다.", []),
    ("Kim Moss received transfer FT-720.", "Dana Reed said that Kim Moss received transfer FT-720.", []),
])
def test_each_check(fact, passage, codes):
    assert _found(fact, passage, "한도윤" if checks.KOREAN.search(fact) else "Robin Vale") == codes


@pytest.mark.parametrize(("fact", "passage", "writer", "shown"), [
    ("Robin Vale signed the lease.", "I signed the lease.", "Sam Vale", True),
    ("Robin Vale signed the lease.", "I signed the lease.", "Robin Vale", False),
    ("Robin Vale signed the lease.", "I signed the lease.", "+1 604 555 0100", False),
    ("Robin Vale signed the lease.", "I signed the lease.", "", False),
    ("Robin Vale signed the lease.", "Thank you for signing your lease.", "Sam Reed", False),
    ("Robin Vale signed the lease.", "Robin signed it.", "Sam Reed", False),
    ("Robin Vale signed the lease.", "He signed it on Monday.", "Sam Reed", False),  # perhaps Robin
    ("한도윤은 계약서에 서명했다.", "그 사람이 서명했어요.", "박서윤", False),
    ("Both windows were locked.", "I locked them.", "Sam Reed", False),
    ("The lease was signed.", "I signed it.", "Sam Reed", False),
    ("한도윤은 계약서에 서명했다.", "제가 서명했습니다.", "박서윤", True),
    ("한도윤은 계약서에 서명했다.", "제가 서명했습니다.", "한도윤", False),
    ("한도윤은 계약서에 서명했다.", "도윤이가 서명했어요.", "박서윤", False),
    ("임대인은 계약서에 서명했다.", "제가 서명했습니다.", "박서윤", False),
    ("여행사 물결투어는 예약을 취소했다.", "제가 취소했습니다.", "박서윤", False),
])
def test_somebody_else_is_named_only_when_it_is_certain(fact, passage, writer, shown):
    person = [r.check.text for r in checks.checks(fact, passage, writer) if r.wording.code == "person" and r.check]
    name = "한도윤" if checks.KOREAN.search(fact) else "Robin Vale"
    assert person == ([f"The fact is about {name}. These words were written by {writer}. "
                       "Check that they are about the same person."] if shown else [])


def test_the_dates_are_named_and_only_what_was_compared_is_said():
    one, = checks.checks("Robin Vale left on 3 May 2024.", "I left on May 4, 2024.", "Robin Vale")
    assert one.check.text == "The fact says 3 May 2024. These words say 4 May 2024. They may be about different things."
    same = checks.checks("Robin Vale paid $50 on 3 May 2024.", "I paid $50 on 3 May 2024.", "Robin Vale")
    assert {r.wording.compares for r in same} == {"amounts", "dates"} and not any(r.check for r in same)
    assert checks.checks("Robin Vale paid $50.", "I paid.", "Robin Vale") == []


def test_long_passages_and_other_scripts_are_not_judged():
    assert _found("Robin Vale filed form AB-311.", "I filed AB-312." + " More words." * 20) == []
    assert _found("Robin Vale filed form AB-311.", "AB-312を提出しました。") == []


def test_a_link_in_two_languages_needs_the_check_in_both(monkeypatch):
    monkeypatch.setattr(checks, "OFF", frozenset({("amount", "ko")}))
    assert _found("Robin Vale paid $1,250.", "I paid $125.") == ["amount"]
    assert _found("한도윤은 50만 원을 냈다.", "5만 원 냈습니다.") == []
    assert _found("Robin Vale paid $1,250.", "$125 냈습니다.") == []


def test_what_is_off_is_what_the_measuring_said(monkeypatch):
    """tests/fixtures/suggestion-checks/README.md, "Evidence links". A check goes on only after a new set by somebody else."""
    assert SHIPPED == {("amount", "ko"), ("place", "en")}
    monkeypatch.setattr(checks, "OFF", SHIPPED)
    assert _found("Robin Vale paid $1,250.", "I paid $125.") == ["amount"]
    assert _found("한도윤은 50만 원을 냈다.", "5만 원 냈습니다.") == []
    assert _found("한도윤은 402호에 산다.", "저는 204호에 삽니다.") == ["place"]
    assert _found("Robin Vale lives in Unit 12.", "I live in Unit 21.") == []


# ------------------------------------------------------------------ with records


def _answer(user, case, proposal_id):
    return suggestion_checks.for_keys(user, case, [f"proposal:{proposal_id}"])[f"proposal:{proposal_id}"]


@pytest.mark.django_db
def test_a_chat_message_is_compared_with_the_fact_and_its_sender(user, client, receipt_case, monkeypatch):  # noqa: F811
    run, proposal_id = _chat_suggestion(user, client, receipt_case, sender="Sam Whitlock")
    assert "person" not in {c.code for c in _answer(user, receipt_case, proposal_id).found}  # the message names Dana
    FactualProposition.objects.filter(proceeding=receipt_case).update(text="Robin Vale received the deposit refund.")
    found = {c.code: c.text for c in _answer(user, receipt_case, proposal_id).found}
    assert "written by Sam Whitlock" in found["person"] and "no_direction" in found
    # Edited since, the message no longer says who wrote these words.
    ChatMessage.objects.filter(run=run).update(edited=True)
    assert "person" not in {c.code for c in _answer(user, receipt_case, proposal_id).found}
    ChatMessage.objects.filter(run=run).update(edited=False)
    monkeypatch.setattr(checks, "OFF", frozenset((code, language) for code in checks.CODES for language in ("en", "ko")))
    answer = _answer(user, receipt_case, proposal_id)
    assert "person" not in {c.code for c in answer.found} and not {"amounts", "references", "dates"} & set(answer.skipped)
    assert not EvidenceUse.objects.filter(proceeding=receipt_case).exists()


@pytest.mark.django_db
def test_who_wrote_them_costs_the_same_for_one_or_many(user, client, receipt_case):  # noqa: F811
    _, proposal_id = _chat_suggestion(user, client, receipt_case)
    anchor = LinkBasis.objects.select_related("anchor__version").get(proposal_id=proposal_id).anchor
    with CaptureQueriesContext(connection) as seen:
        assert checks.writers([anchor]) == checks.writers([anchor] * 50) == {anchor.pk: "Dana Whitlock"}
    assert len(seen) == 2


@pytest.mark.django_db
def test_an_email_line_has_its_sender_only_in_the_senders_own_text(user, client, receipt_case):  # noqa: F811
    said = "Transfer R-1709 landed in my account this morning."
    _set_fact(receipt_case, "Dana Whitlock received transfer R-1709.")
    message = EmailMessage()
    message["From"] = "Dana Whitlock <dana@hint.example.invalid>"
    message["To"] = "Reader <reader@hint.example.invalid>"
    message["Date"] = format_datetime(datetime(2026, 5, 9, 9, tzinfo=UTC))
    message["Subject"] = "Unit 4"
    message["Message-ID"] = "<w1@hint.example.invalid>"
    message.set_content(f"Hi Lee,\n\n{said}\n\nDana")
    version = ingest(user, message.as_bytes(), "writer.eml")
    if version.extraction_runs.order_by("-generation").first().status == "pending":
        process(version)
    row = next(r for r in _search(client)["candidates"] if r["proposal_id"] and r["quote"] == said)
    anchor = LinkBasis.objects.select_related("anchor__version").get(proposal_id=row["proposal_id"]).anchor
    assert checks.writers([anchor]) == {anchor.pk: "Dana Whitlock"}
    anchor.quote = "landed in my account"  # part of a sentence
    assert checks.writers([anchor]) == {}
    anchor.quote = said
    sender = CorrespondenceParticipant.objects.get(role="from", correspondence__email__native_version=anchor.version)
    sender.pk = None
    sender.display_name = "Sam Reed"
    sender.position = 7 if hasattr(sender, "position") else 0
    sender.save()
    assert checks.writers([anchor]) == {}  # two senders
