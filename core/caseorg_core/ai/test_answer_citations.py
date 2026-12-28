"""How answers link to pages, quotes and identifiers."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from caseorg_core.ai.tests import PUBLIC_TEXT, ai_world, world  # noqa: F401 - pytest fixtures
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import UseGrant

from caseorg_core.ai.models import AiProfile, AiQuestion
from caseorg_core.ai.services import providers as provider_service


def test_same_page_citation_never_substitutes_an_unrelated_excerpt():
    from .services.answer_sources import citations

    sources = [{"label": "COR-1", "version": 1, "page": 1, "quote": text}
               for text in ["From: registry", "Hearing at noon"]]

    def quotes(answer):
        return [s["quote"] for s in citations(answer, sources) if s["cited"]]

    assert quotes("At noon [COR-1 v1 p.1 #2]") == ["Hearing at noon"]
    assert quotes("Hearing at noon [COR-1 v1 p.1]") == ["Hearing at noon"]
    assert quotes("At noon [COR-1 v1 p.1]") == [""]
    assert quotes("At noon [COR-1 v1 p.1 #3]") == []


def test_numbered_headers_must_agree_with_the_prompt_not_tools():
    from .services.answer_sources import citations, clean_answer

    sources = [{"label": "COR-0004", "version": 1, "page": 1, "quote": text}
               for text in ["Header", "Revised drawing required.", "A tool result."]]

    def cited(answer):
        return [row["quote"] for row in citations(answer, sources, numbered_count=2) if row["cited"]]

    assert cited("Pending [2] COR-0004 v1 p.1: revised drawing") == ["Revised drawing required."]
    assert cited("Pending [2] COR-0004 v1 p.2") == []
    assert cited("Pending [2] COR-0004 v1 p.1 #1") == []
    assert cited("Pending [COR-0004 v1 p.1 #3]") == []
    assert cited("Paragraph [2]") == []
    assert not clean_answer("[2] EV-0043 v1 p.2 #2")
    assert not clean_answer("[1]")
    assert clean_answer("[LABEL vN p.P #1]\nPending") == "Pending"


def test_quote_links_require_a_unique_literal_match():
    from .services.selection_answer import _match_quotes

    sources = [{"quote": s} for s in ["Order 5521,\n balcony membrane materials", "Order 5521, other goods"]]
    assert _match_quotes(["Order 5521, balcony membrane materials"] * 2, sources) == ({0}, False)
    for quote in ["Order 5521", "Order 5522", "balcony membrane material", "der 5521, other goods", "5521"]:
        assert _match_quotes([quote], sources) == (set(), True)


def test_selected_llama_keeps_uncited_dependencies_and_ignores_generated_links(ai_world):
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    q = AiQuestion.objects.create(user=ai_world["user"], proceeding=ai_world["C1"], profile=profile,
                                  requested_destination="local_ai", question="What is pending?",
                                  scope_labels=["EV-9501", "EV-9502"])
    raw = json.dumps({"answer": "Approval pending [EV-9502 v1 p.1]", "EV-9502": [], "EV-9501": [
        "approval request remains pending", "approval request remains pending", "invented quote",
    ]})
    with patch.object(provider_service.LocalCompatibleAdapter, "complete", return_value=raw):
        provider_service._execute_question(q)
    url = f"/api/proceedings/C1/ai/questions/{q.pk}"
    result = ai_world["client"].get(url).json()
    assert "Some quotes" in result["answer"] and "EV-9502" not in result["answer"]
    assert [c["label"] for c in result["citations"]] == ["EV-9501"]
    UseGrant.objects.filter(acquisition__evidence_item__label="EV-9502").update(status="revoked")
    hidden = ai_world["client"].get(url).json()
    assert "no longer available" in hidden["answer"] and not hidden["citations"]


@pytest.mark.skipif(os.getenv("CASEORG_TEST_LOCAL_CITATIONS") != "1", reason="requires local Ollama with qwen3.5:4b-q4_K_M")
def test_real_local_receipt_and_summary_citations(ai_world):
    user, case = ai_world["user"], ai_world["C1"]
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M",
                                       base_url="http://127.0.0.1:11434", timeout_s=300)
    examples = [
        ("EV-0043", "Which order number appears on the Harbour Supply delivery receipt? Quote and cite it.",
         ["Delivery receipt - Harbour Supply Co. (synthetic)\nOrder 5521, balcony membrane materials",
          "RECEIVED IN GOOD ORDER\nDelivered 215 widgets on May 8, 2024\nSigned: site supervisor"], "5521", 1),
        ("COR-0004", "Summarise the selected material. Cover what it is, who is involved, the key dates, and "
         "anything anyone asks for, agrees to or promises. Keep it short and quote the passages you rely on.",
         ["From: Property Manager\nSubject: Renovation request",
          "Our consultant has reviewed the balcony membrane drawings. The review is attached.\n"
          "The approval request remains pending until a revised drawing is received."], "revised drawing", 2),
    ]
    for label, question, pages, expected, page in examples:
        make_source(user, case, label, [(text, "embedded") for text in pages])
        q = AiQuestion.objects.create(user=user, proceeding=case, profile=profile, requested_destination="local_ai",
                                      question=question, scope_labels=[label])
        provider_service._execute_question(q)
        result = ai_world["client"].get(f"/api/proceedings/C1/ai/questions/{q.pk}").json()
        assert result["status"] == "ok", result["error_detail"]
        assert expected in result["answer"]
        assert [(c["label"], c["page"]) for c in result["citations"]] == [(label, page)]
        assert expected in result["citations"][0]["quote"]


def test_local_reference_alone_is_not_an_answer(ai_world):
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    q = AiQuestion.objects.create(user=ai_world["user"], proceeding=ai_world["C1"], profile=profile,
                                  requested_destination="local_ai", question="What is pending?", scope_labels=["EV-9501"])
    for raw in ["not JSON", json.dumps({"answer": "[1] EV-9501 v1 p.1 #1", "quotes": [PUBLIC_TEXT]})]:
        with patch.object(provider_service.LocalCompatibleAdapter, "complete", return_value=raw):
            provider_service._execute_question(q)
        assert q.status == AiQuestion.Status.PROVIDER_ERROR and not q.answer and not q.citations


def test_selected_receipt_identifier_cites_its_own_page_and_preserves_other_sources(ai_world):
    user, case = ai_world["user"], ai_world["C1"]
    profile = AiProfile.objects.create(name="Local", kind="local_ollama", model_id="qwen3.5:4b-q4_K_M")
    make_source(user, case, "EV-0043", [
        ("Order 5521, balcony membrane materials", "embedded"),
        ("Delivered 215 widgets on May 8, 2024", "embedded"),
    ])
    question = AiQuestion.objects.create(
        user=user, proceeding=case, profile=profile, requested_destination="local_ai",
        question="Was it approved and what was the order number?", scope_labels=["EV-9501", "EV-0043"],
    )
    raw = json.dumps({"answer": "Approval pending. The order number on EV-0043 is '5521'.",
                      "EV-9501": ["approval request remains pending"],
                      "EV-0043": ["Delivered 215 widgets on May 8, 2024"]})
    with patch.object(provider_service.LocalCompatibleAdapter, "complete", return_value=raw):
        provider_service._execute_question(question)
    result = ai_world["client"].get(f"/api/proceedings/C1/ai/questions/{question.pk}").json()
    assert sorted((c["label"], c["page"]) for c in result["citations"]) == [("EV-0043", 1), ("EV-9501", 1)]
    assert any("Order 5521" in c["quote"] for c in result["citations"])


def test_identifier_links_do_not_guess_between_pages_or_documents():
    from .services.selection_answer import _identifier_links

    receipt = {"label": "EV-1", "version": 1, "quote": "Order 5521"}
    unrelated = {**receipt, "quote": "Delivered 215 widgets"}
    assert _identifier_links("5521", [receipt, unrelated], {1}, "Which order number?") == ({0}, False)
    assert _identifier_links("5521", [receipt, unrelated], {0, 1}, "Which order number?") == ({0}, False)
    assert _identifier_links("Order number on EV-2 is 5521", [receipt, unrelated], {1}) == (set(), True)
    assert _identifier_links("Order 5521", [receipt, receipt, unrelated], {2}) == (set(), True)
    assert _identifier_links("Order 5521", [dict(receipt, label="EV-2"), unrelated], {1}) == (set(), True)
    assert _identifier_links("Order 5521", [dict(receipt, quote="Order 55210"), unrelated], {1}) == (set(), True)
    assert _identifier_links("Invoice 5521", [receipt, unrelated], {1}) == (set(), True)


def test_selected_quotes_cannot_cross_documents_or_infer_a_page_from_repeated_words():
    from .services import selection_answer

    passages = [
        {"label": "EV-1", "version": 1, "page": 1, "quote": "Drawings were sent for review."},
        {"label": "EV-1", "version": 1, "page": 2, "quote": "The approval request is still pending."},
        {"label": "EV-2", "version": 1, "page": 1, "quote": "Received in good order."},
    ]
    adapter = SimpleNamespace(complete=lambda *a, **kw: json.dumps({
        "EV-1": ["Drawings were sent for review.", "Received in good order."],
        "EV-2": [], "answer": "The approval request is still pending.",
    }))
    _, matches, missed = selection_answer.generate(adapter, None, "What happened?", passages)
    assert missed and matches == {0, 1}
    duplicate = dict(passages[1], page=3)
    _, matches, missed = selection_answer.generate(adapter, None, "What happened?", [*passages, duplicate])
    assert missed and matches == {0}


def test_a_korean_date_with_added_spaces_still_links_to_its_page():
    from .services.selection_answer import _match_quotes

    pages = [{"quote": "임대차계약서 2024년 1월 5일"}, {"quote": "보증금은 2025년 3월 2일에 전액 지급되었습니다."}]
    assert _match_quotes(["보증금은 2025 년 3 월 2 일에 전액 지급되었습니다."], pages) == ({1}, False)
    assert _match_quotes(["보증금은 2025 년 3 월 12 일에 전액 지급되었습니다."], pages) == (set(), True)
