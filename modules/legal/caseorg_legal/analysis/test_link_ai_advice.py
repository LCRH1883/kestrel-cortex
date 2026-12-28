"""The labelled AI hint beside a waiting evidence suggestion, with a fake model. Synthetic data only."""

from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import embedded, local_settings
from caseorg_core.chats.models import ChatMessage
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review.models import Restriction

from .models import FactualProposition
from .services import link_ai_advice, link_ai_direction, link_email_statement
from .test_evidence_matching import _search, _seed_archive_chat, receipt_case  # noqa: F401

FACT = "Dana Whitlock received the deposit refund."
SAID = "The deposit refund landed in my account this morning, Dana."


@pytest.fixture
def jobs(settings, monkeypatch):
    """Switched on for English, with the queue and the model replaced. ``jobs.run()`` is the worker."""
    settings.CASEORG_AI_DIRECTION_LANGUAGES = "en"
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    monkeypatch.setattr(local_settings, "enabled", lambda key: key == "facts")
    monkeypatch.setattr(embedded, "available", lambda: True)
    cache.clear()

    class Jobs(list):
        asked, answer = [], link_ai_direction.DirectionSuggestion("supports", ai_suggested=True)

        def run(self):
            while self:
                task, *args = self.pop(0)
                assert task == link_ai_advice.TASK
                link_ai_advice.work_out(*args)

    made = Jobs()
    made.asked = []
    monkeypatch.setattr(link_ai_advice, "async_task", lambda *args: made.append(args))
    monkeypatch.setattr(link_ai_direction, "ask_model",
                        lambda fact, passage, **known: made.asked.append((fact, passage, known)) or made.answer)
    yield made
    cache.clear()


def _set_fact(case, text=FACT):
    fact = FactualProposition.objects.select_related("paragraph").get(proceeding=case, local_id="P1709")
    # The allegation's own paragraph holds the wording, so local AI may read the fact exactly where the case file may.
    fact.paragraph.text = text
    fact.paragraph.save(update_fields=["text"])
    fact.text = text
    fact.save(update_fields=["text"])


@pytest.fixture
def readable_fact(monkeypatch):
    monkeypatch.setattr(link_ai_advice, "permitted_target", lambda _user, _case, proposition: proposition["text"])


def _chat_suggestion(user, client, case, *, sender="Dana Whitlock", text=SAID):
    _set_fact(case)
    run = _seed_archive_chat(user, case, raw=[f"[2026-05-09 08:12 +0000] {sender}: {text}"])
    row, = _search(client)["candidates"]
    assert row["direction"] == "context", row
    return run, row["proposal_id"]


def _ask(client, proposal_id):
    response = client.post(f"/api/proceedings/C1/intelligence/link-advice/{proposal_id}")
    assert response.status_code == 200, response.content
    return response.json()


def test_the_hint_is_worked_out_once_in_the_worker_and_changes_nothing(user, client, receipt_case, jobs, readable_fact):  # noqa: F811
    _, proposal_id = _chat_suggestion(user, client, receipt_case)
    before = Proposal.objects.filter(pk=proposal_id).values().get()
    assert _ask(client, proposal_id) == _ask(client, proposal_id) == {"state": "waiting"}
    assert len(jobs) == 1 and jobs.asked == []
    jobs.run()
    assert _ask(client, proposal_id) == {"state": "ready", "direction": "supports"}
    (fact, passage, known), = jobs.asked
    assert (fact, passage) == (FACT, SAID)
    assert (known["writer"], known["document"], str(known["on"])) == ("Dana Whitlock", "chat", "2026-05-09")
    assert not jobs and Proposal.objects.filter(pk=proposal_id).values().get() == before


def test_an_unsure_model_gives_no_direction_and_a_missing_one_may_be_asked_again(
    user, client, receipt_case, jobs, readable_fact,  # noqa: F811
):
    _, proposal_id = _chat_suggestion(user, client, receipt_case)
    jobs.answer = link_ai_direction.DirectionSuggestion(None, "model_unavailable")
    _ask(client, proposal_id)
    jobs.run()
    assert _ask(client, proposal_id) == {"state": "waiting"} and len(jobs) == 1
    jobs.answer = link_ai_direction.DirectionSuggestion(None, "model_unsure")
    jobs.run()
    assert _ask(client, proposal_id) == {"state": "none", "reason": "model_unsure"} and not jobs


@pytest.mark.parametrize("reason", ["amount", "person", "instruction", "length"])
def test_only_an_unsure_model_is_said_to_be_unsure(user, client, receipt_case, jobs, readable_fact, reason):  # noqa: F811
    _, proposal_id = _chat_suggestion(user, client, receipt_case)
    jobs.answer = link_ai_direction.DirectionSuggestion(None, reason)
    _ask(client, proposal_id)
    jobs.run()
    assert _ask(client, proposal_id) == {"state": "none"}


@pytest.mark.parametrize("why", ["switch", "phone number", "edited", "decided", "sealed", "fact not readable", "long"])
def test_no_hint_and_no_question_to_the_model(user, client, receipt_case, jobs, monkeypatch, settings, why):  # noqa: F811
    if why != "fact not readable":
        monkeypatch.setattr(link_ai_advice, "permitted_target", lambda _user, _case, proposition: proposition["text"])
    run, proposal_id = _chat_suggestion(
        user, client, receipt_case, sender="+1 604 555 0100" if why == "phone number" else "Dana Whitlock",
        text=SAID + " and the bank confirmed it" * 8 if why == "long" else SAID)
    if why == "switch":
        settings.CASEORG_AI_DIRECTION_LANGUAGES = ""
    elif why == "edited":
        ChatMessage.objects.filter(run=run).update(edited=True)
    elif why == "decided":
        Proposal.objects.filter(pk=proposal_id).update(status=Proposal.Status.REJECTED)
    elif why == "sealed":
        Restriction.objects.create(item=run.version.evidence_item, category=Restriction.Category.SEALED, created_by=user)
    assert _ask(client, proposal_id) == {"state": "off"}
    assert not jobs and not jobs.asked


def test_the_worker_checks_access_again(user, client, receipt_case, jobs, readable_fact):  # noqa: F811
    run, proposal_id = _chat_suggestion(user, client, receipt_case)
    _ask(client, proposal_id)
    Restriction.objects.create(item=run.version.evidence_item, category=Restriction.Category.SEALED, created_by=user)
    jobs.run()
    assert jobs.asked == [] and _ask(client, proposal_id) == {"state": "off"}


def test_another_case_or_kind_is_not_found(user, client, receipt_case, jobs, readable_fact):  # noqa: F811
    _, proposal_id = _chat_suggestion(user, client, receipt_case)
    assert client.post(f"/api/proceedings/C2/intelligence/link-advice/{proposal_id}").status_code == 404
    Proposal.objects.filter(pk=proposal_id).update(kind=Proposal.Kind.TASK)
    assert client.post(f"/api/proceedings/C1/intelligence/link-advice/{proposal_id}").status_code == 404
    assert get_user_model().objects.filter(pk=user.pk).exists() and not jobs


def test_an_email_line_is_read_with_its_sender_and_date(user, client, receipt_case, jobs, readable_fact):  # noqa: F811
    said = "Transfer R-1709 landed in my account this morning."
    _set_fact(receipt_case, "Dana Whitlock received transfer R-1709.")
    message = EmailMessage()
    message["From"] = "Dana Whitlock <dana@hint.example.invalid>"
    message["To"] = "Reader <reader@hint.example.invalid>"
    message["Date"] = format_datetime(datetime(2026, 5, 9, 9, tzinfo=UTC))
    message["Subject"] = "Unit 4"
    message["Message-ID"] = "<h1@hint.example.invalid>"
    message.set_content(f"Hi Lee,\n\n{said}\n\nDana")
    version = ingest(user, message.as_bytes(), "hint.eml")
    if version.extraction_runs.order_by("-generation").first().status == "pending":
        process(version)
    rows = [row for row in _search(client)["candidates"] if row["proposal_id"] and row["quote"] == said]
    assert rows, "the email line should wait for review"
    assert _ask(client, rows[0]["proposal_id"]) == {"state": "waiting"}
    jobs.run()
    (_, _, known), = jobs.asked
    assert (known["writer"], known["document"], str(known["on"])) == ("Dana Whitlock", "email", "2026-05-09")


@pytest.mark.parametrize(("body", "line", "whole"), [
    ("Hi Lee,\nI paid it. It cleared.\nDana", "I paid it. It cleared.", True),
    ("Hi Lee,\nI paid it. It cleared.\nDana", "It cleared.", True),
    ("I never said I paid it.", "I paid it.", False),
    ("I paid it if Lee is right.", "I paid it", False),
    ("I paid it\nDana", "I paid it", True),
    ("I paid it. I paid it.", "I paid it.", False),
])
def test_part_of_a_sentence_is_never_read_alone(body, line, whole):
    assert link_email_statement.is_whole_text(body, line) is whole
