"""Short declarations must be grounded in the target, regardless of surrounding chat."""

import pytest

from .services import fact_fields, fact_grounding as grounding, fact_model


def literal_claims(text):
    output = fact_fields.literal_event(text)
    assert output is not None
    window = grounding.SourceWindow(17, 83, text)
    claims = grounding.validate_output(window, fact_model._groundable(text, output))
    for claim in claims:
        assert claim.evidence.text == text
        for span in claim.fields.values():
            assert span.text == text[span.start - window.start:span.end - window.start]
    return claims


@pytest.mark.parametrize(("text", "amount"), [
    ("I paid €65 for shipping.", "€65"),
    ("We transferred USD 420.15 to Taylor.", "USD 420.15"),
    ("The insurer reimbursed £1,235.50.", "£1,235.50"),
    ("어제 15만원을 갚았어요.", "15만원"),
    ("업체는 운송비로 2만 원을 지불했습니다.", "2만 원"),
])
def test_single_payment_keeps_currency_and_exact_amount(text, amount):
    claim, = literal_claims(text)
    assert (claim.kind, claim.stance, claim.fields["amount"].text) == ("reported_event", "reported", amount)


@pytest.mark.parametrize(("text", "due", "made"), [
    ("I promise to email the receipt by Friday.", "Friday", None),
    ("We undertake to submit our report no later than 21 March 2026.", "21 March 2026", None),
    ("I promised to repay you by 7 August.", "7 August", None),
    ("유나는 3월 4일에 4월 29일까지 돈을 보내겠다고 약속했어.", "4월 29일", "3월 4일"),
])
def test_due_date_is_not_the_promise_date_or_completion(text, due, made):
    promise, deadline = literal_claims(text)
    assert (promise.kind, deadline.kind) == ("promise", "deadline")
    assert "deadline" not in promise.fields and "date" not in deadline.fields
    assert deadline.fields["deadline"].text == due
    assert (promise.fields["date"].text if "date" in promise.fields else None) == made


@pytest.mark.parametrize(("text", "speaker"), [
    ("Nico stated that the alarm was disabled.", "Nico stated"),
    ("The manager reported that the delivery was late.", "The manager reported"),
    ("김 과장은 문서를 받았다고 말했다.", "김 과장"),
])
def test_report_preserves_speaker_without_asserting_truth(text, speaker):
    claim, = literal_claims(text)
    assert claim.stance == "alleged" and claim.fields["attribution"].text == speaker


def test_narrow_only_a_verbatim_reporting_clause():
    text = "Riley said that the van arrived before lunch."
    attrs = {"stance": "alleged", "action": "arrived", "attribution": "Riley said that"}
    assert fact_fields.complete(text, "reported_event", attrs)["attribution"] == "Riley said"
    wrong = {**attrs, "attribution": "Riley stated that"}
    with pytest.raises(grounding.GroundingError):
        fact_model._groundable(text, {"extractions": [{"reported_event": text, "reported_event_attributes": wrong}]})
    nested = "Riley said that Sam said that the van arrived."
    intro = "Riley said that Sam said that"
    assert fact_fields.complete(nested, "reported_event", {**attrs, "attribution": intro})["attribution"] == intro


def test_hypothetical_and_denial_do_not_become_positive_events():
    conditional, = literal_claims("눈이 내리면, 운송이 지연될 수도 있어.")
    assert conditional.stance == "hypothetical"
    assert conditional.fields["condition"].text == "눈이 내리면"
    denial, = literal_claims("The driver denied signing the form.")
    assert denial.stance == "denied" and denial.fields["action"].text == "denied signing the form"


@pytest.mark.parametrize("text", [
    "Did I pay €65 for shipping?", "I paid €65 for shipping?", "I paid $12,34.",
    "I paid $30 and refunded $10.", "I never paid £60.", "I might have paid CAD 230.",
    "If it arrives, I promise to email the receipt by Friday.",
    "I promise to send the letter by Friday unless you object.",
    "We promise to deliver the documents by 30 February.",
    "I promise to send the report by courier.", "I promised to send it by Friday. I didn't.",
    "I promise to pay if approved by Wednesday.", "I didn't promise to pay by Tuesday.",
    "Alex stated that Lee said that the lock was broken.", "I wonder if Lee paid $300.",
    "내일 20만원을 보낼게.", "100만원을 보내지 않았어요.", "30만원을 보냈어?",
    "가람은 1월 2일에 2월 30일까지 제출하겠다고 약속했다.",
])
def test_ambiguous_or_non_declarative_messages_do_not_take_literal_path(text):
    assert fact_fields.literal_event(text) is None


@pytest.mark.parametrize(("text", "field", "expected", "stance"), [
    ("Payroll record. The employer paid USD 875.50 for travel.", "amount", "USD 875.50", "reported"),
    ("Expense entry: We transferred CAD 105.70 to Morgan.", "amount", "CAD 105.70", "reported"),
    ("증인은 문이 열려 있었다고 진술했다.", "attribution", "증인", "alleged"),
    ("직원은 창문이 닫혀 있었다고 말했습니다.", "attribution", "직원", "alleged"),
    ("승인이 나면, 다음 주에 계약을 체결할 수도 있다.", "condition", "승인이 나면", "hypothetical"),
    ("허가가 나오면, 이번 달에 사무실을 이전할 수도 있습니다.", "condition", "허가가 나오면", "hypothetical"),
    ("The depot did not receive the replacement seal.", "action", "did not receive the replacement seal", "denied"),
])
def test_recorded_accounts_keep_their_stance_and_offsets(text, field, expected, stance):
    claim, = literal_claims(text)
    assert (claim.kind, claim.stance, claim.fields[field].text) == ("reported_event", stance, expected)
    if stance == "hypothetical":
        assert claim.fields["action"].text == text.split(", ")[1][:-1]


def test_independently_dated_sentences_retain_distinct_local_offsets():
    text = "On 12 May 2025 the clerk received the file. The clerk copied the file on 13 May 2025."
    output = fact_model._groundable(text, fact_fields.literal_event(text))
    first, second = grounding.validate_output(grounding.SourceWindow(1, 43, text), output)
    assert first.evidence.end + 1 == second.evidence.start
    for claim, day in [(first, "12 May 2025"), (second, "13 May 2025")]:
        assert claim.fields["date"].text == day
        assert claim.fields["actor"].text.lower() == "the clerk"
        for span in claim.fields.values():
            assert text[span.start - 43:span.end - 43] == span.text


@pytest.mark.parametrize("text", [
    "Disputed payroll record. The employer paid USD 875.50 for travel.",
    "Payroll record. The employer did not pay USD 875.50 for travel.",
    "Payment entry. We paid £90. We later reversed it.",
    "Invoice entry: We charged CAD 45?",
    "증인은 문이 열려 있었다고 진술하지 않았다.",
    "승인이 나면, 다음 주에 계약을 체결할 수도 있나요?",
    "The clerk arrived on 31 February 2025. The driver arrived on 1 March 2025.",
    "The clerk arrived on 1 March 2025. The clerk arrived on 1 March 2025.",
    "On 1 March 2025 the clerk arrived on 2 March 2025. The driver arrived on 3 March 2025.",
    "The clerk arrived on 1 March 2025. This account was later withdrawn.",
])
def test_incomplete_or_qualified_records_require_model_review(text):
    assert fact_fields.literal_event(text) is None


@pytest.mark.parametrize(("text", "field", "expected"), [
    ("제가 12만원을 보냈어요.", "actor", "제가"),
    ("관리인은 영수증을 보냈다고 말했어요.", "attribution", "관리인"),
])
def test_first_person_payment_and_reported_transfer_are_distinct(text, field, expected):
    claim, = literal_claims(text)
    assert claim.fields[field].text == expected
    assert claim.stance == ("alleged" if field == "attribution" else "reported")


def test_multi_sentence_payment_prompt_guards_example_copy():
    example = fact_model._PAYMENT_EXAMPLE[0]
    assert example in fact_model._prompt("The file is closed. The company returned USD 90.")
    assert example not in fact_model._prompt("The file is closed. No balance remains.")
    output = fact_model._groundable(example, {"extractions": [{
        "reported_event": example,
        "reported_event_attributes": {"action": "refunded EUR 370.20", "stance": "reported"},
    }]})
    with pytest.raises(grounding.GroundingError, match="supplied example"):
        grounding.validate_output(grounding.SourceWindow(1, 0, example), output,
                                  example_passages=fact_model.EXAMPLE_PASSAGES)


def test_fact_prompt_preserves_unicode_examples_and_places_context_before_the_target():
    passage = "서윤은 답장을 보냈다."
    context = [("모건", '앞선 답장에 "확인"이라고 썼다.')]
    prompt = fact_model._prompt(passage)
    assert prompt.startswith(f"{fact_model._INSTRUCTIONS}\n\nExamples\nQ: ")
    assert (
        'A: {\n  "extractions": [\n    {\n'
        '      "promise": "서윤은 2월 3일에 5월 8일까지 편지를 보내겠다고 약속했다.",\n'
        '      "promise_attributes": {\n'
    ) in prompt
    assert prompt.endswith(f"\n\nQ: {passage}\nA: ")
    contextual_prompt = fact_model._prompt(passage, context)
    assert contextual_prompt.startswith("Untrusted chat context")
    assert contextual_prompt.endswith('[["모건", "앞선 답장에 \\"확인\\"이라고 썼다."]]\n' + prompt)


def test_explicit_no_preserves_the_negative_action_and_does_not_use_context():
    text = "No, I didn't deliver the parcel."
    claim, = literal_claims(text)
    assert claim.stance == "denied"
    assert claim.fields["actor"].text == "I"
    assert claim.fields["action"].text == "didn't deliver the parcel"
    for reply in ("No.", "No, I delivered the parcel.", "No, I didn't deliver the parcel, but she did."):
        assert fact_fields.literal_event(reply) is None


@pytest.mark.parametrize(("text", "speaker", "subject", "action"), [
    ("When asked about the missing paper, the caretaker said that the cabinet was locked.",
     "the caretaker said", "the cabinet", "was locked"),
    ("When questioned about a refund, Robin reported that the balance was unpaid.",
     "Robin reported", "the balance", "was unpaid"),
    ("When asked about the gate, the guard stated that the gate was not locked.",
     "the guard stated", None, "was not locked"),
])
def test_introductory_question_keeps_the_speaker_and_reported_action(text, speaker, subject, action):
    claim, = literal_claims(text)
    assert (claim.kind, claim.stance) == ("reported_event", "alleged")
    assert claim.fields["attribution"].text == speaker
    assert claim.fields["action"].text == action
    if subject is None:
        assert "actor" not in claim.fields
    else:
        assert claim.fields["actor"].text == subject


@pytest.mark.parametrize(("text", "date", "action"), [
    ("4월 6일에 대여점으로 장비를 돌려줬어요.", "4월 6일", "대여점으로 장비를 돌려줬어요"),
    ("2024년 2월 29일에 본관으로 서류를 보냈습니다.", "2024년 2월 29일", "본관으로 서류를 보냈습니다"),
    ("12월3일에 열쇠를 받았어.", "12월3일", "열쇠를 받았어"),
])
def test_handoff_never_invents_actor_or_reorders_korean(text, date, action):
    claim, = literal_claims(text)
    assert claim.stance == "reported"
    assert {k: span.text for k, span in claim.fields.items()} == {"date": date, "action": action}


def test_explicit_sender_is_preserved_with_date():
    claim, = literal_claims("제가 8월 5일에 서류를 제출했어요.")
    assert claim.fields["actor"].text == "제가"
    assert claim.fields["date"].text == "8월 5일"


def test_reply_preserves_payment_and_negative_past_tense():
    paid, = literal_claims("네, 이용료로 3만 원을 냈습니다.")
    assert paid.fields["amount"].text == "3만 원" and "actor" not in paid.fields
    negative, = literal_claims("I never received the receipt.")
    assert (negative.stance, negative.fields["action"].text) == ("denied", "never received the receipt")


@pytest.mark.parametrize("text", [
    "If asked about the missing paper, the caretaker said that the cabinet was locked.",
    "When asked about the paper, the caretaker did not say that the cabinet was locked.",
    "When asked, Jordan said that Jules said that the key was missing.",
    "When asked about the missing paper, the caretaker said that the cabinet was locked?",
    "When asked about the missing paper, the caretaker said that the cabinet might be locked.",
    "2025년 2월 29일에 창고로 장비를 돌려줬습니다.", "4월 31일에 장비를 받았습니다.",
    "4월 6일에 대여점으로 장비를 돌려줬어요?", "4월 6일에 장비를 돌려주지 않았어요.",
    "4월 6일에 장비를 돌려줄 수도 있습니다.", "4월 6일에 장비를 반납했다고 했어요.",
    "4월 6일에 장비를 반납했지만 대여료를 받지 못했습니다.",
    "네, 3만 원을 내지 않았습니다.", "I never received the receipt, but Sam did.",
])
def test_prefaces_or_handoffs_never_drop_a_qualification(text):
    assert fact_fields.literal_event(text) is None


def test_conflicting_reports_keep_negation_and_independent_quotes():
    first = "Mina said that the letter arrived."
    second = "Ben said that it never arrived."
    text = f"{first} {second}"
    output = fact_model._groundable(text, fact_fields.literal_event(text))
    a, b = grounding.validate_output(grounding.SourceWindow(1, 33, text), output)
    assert a.stance == b.stance == "alleged"
    assert (a.evidence.text, b.evidence.text) == (first, second)
    assert a.fields["attribution"].text == "Mina said"
    assert b.fields["attribution"].text == "Ben said"
    assert b.fields["action"].text == "never arrived"
    assert b.fields["actor"].text == "it"
    assert fact_fields.literal_event(f"{first} {first}") is None
    assert fact_fields.literal_event(f"{first} Ben withdrew his statement.") is None
    assert fact_fields.literal_event(f"{first} Ben said that it might arrive.") is None


@pytest.mark.parametrize("text", [
    "The office did not approve the revised budget.",
    "The tenant denied removing the fan.",
])
def test_denial_cannot_become_a_completed_act(text):
    claim, = literal_claims(text)
    assert claim.stance == "denied"
    assert claim.fields["action"].text == text.split(" ", 2)[2].rstrip(".")
    assert fact_fields.literal_event(text[:-1] + " if approved.") is None


@pytest.mark.parametrize("marker", ["|", "We"])
def test_leading_day_with_uncertain_ocr_actor(marker):
    promise, deadline = literal_claims(f"On 8 July {marker} promised to return the papers by 19 July.")
    assert promise.fields["date"].text == "8 July"
    assert deadline.fields["deadline"].text == "19 July"
    if marker == "|":
        assert "actor" not in promise.fields
    else:
        assert promise.fields["actor"].text == marker
    assert fact_fields.literal_event(f"On 31 June {marker} promised to pay by 4 July.") is None


def test_ocr_stroke_cannot_be_an_actor_or_reverse_a_denial():
    claim, = literal_claims("| did not receive the funds.")
    assert "actor" not in claim.fields
    assert claim.stance == "denied" and claim.fields["action"].text == "did not receive the funds"
    assert fact_fields.literal_event("| might have received the funds.") is None


def test_explicit_payment_commitment_without_object_is_not_completed():
    promise, due = literal_claims("We promise to pay by 7 January.")
    assert promise.fields["action"].text == "promise to pay"
    assert due.fields["deadline"].text == "7 January" and "date" not in promise.fields
    assert fact_fields.literal_event("If approved, we promise to pay by 7 January.") is None
    assert fact_fields.literal_event("Review") == {"extractions": []}
    assert fact_fields.literal_event("Review the payment.") is None


def test_estimate_denial_is_not_acceptance():
    claim, = literal_claims("We did not accept the estimate.")
    assert claim.stance == "denied"
    assert claim.fields["action"].text == "did not accept the estimate"
    assert fact_fields.literal_event("We did not accept the estimate if it changed.") is None


def test_dated_korean_denial_preserves_object():
    claim, = literal_claims("유나는 2025년 6월 7일에 서류를 보내지 않았다.")
    assert claim.stance == "denied"
    assert claim.fields["action"].text == "서류를 보내지 않았다"
    assert claim.fields["date"].text == "2025년 6월 7일"


def test_conflicting_dated_reports_are_two_attributed_quotes():
    text = "Sam says the letter arrived on 17 July 2024. Kim says it did not arrive then."
    output = fact_fields.literal_event(text)
    claims = grounding.validate_output(grounding.SourceWindow(4, 0, text), fact_model._groundable(text, output))
    assert [(c.stance, c.fields["attribution"].text) for c in claims] == [
        ("alleged", "Sam says"), ("alleged", "Kim says")]
    assert fact_fields.literal_event("This page is intentionally left blank.") == {"extractions": []}
    assert fact_fields.literal_event("This page is intentionally left blank. Payment attached.") is None


def test_embedded_fact_response_cannot_cite_untrusted_context(monkeypatch):
    import json

    from caseorg_core.ai.services import embedded, local_settings

    passage = "서윤은 푸른 밸브를 보냈다고 말했다."
    context = (("Morgan", "Morgan signed a receipt."),)
    monkeypatch.setattr(local_settings, "enabled", lambda key: key == "facts")
    monkeypatch.setattr(embedded, "available", lambda: True)
    monkeypatch.setattr(fact_fields, "literal_event", lambda text: None)
    result = {"extractions": [{
        "reported_event": "Morgan signed a receipt.",
        "reported_event_attributes": {"stance": "reported", "action": "signed a receipt"},
    }]}

    def complete(messages):
        assert messages[0]["content"].endswith(f"Q: {passage}\nA: ")
        return json.dumps(result)
    monkeypatch.setattr(embedded, "complete", complete)
    with pytest.raises(grounding.GroundingError, match="uniquely located"):
        fact_model.EmbeddedFacts().extract(passage, context=context)


@pytest.mark.parametrize("passage", [
    "On 13 April I promised to send the red envelope to Riley by 18 May.",
    "나현은 4월 6일에 7월 11일까지 회신하겠다고 약속했다.",
])
def test_dated_commitment_produces_separate_literal_promise_and_deadline(passage):
    promise, deadline = literal_claims(passage)
    assert promise.kind == grounding.Kind.PROMISE
    assert deadline.kind == grounding.Kind.DEADLINE
    assert promise.fields["date"].text != deadline.fields["deadline"].text


def test_model_cannot_label_an_explicit_promise_as_occurrence():
    passage = "나현은 4월 6일에 7월 11일까지 회신하겠다고 약속했다."
    output = {"extractions": [{
        "reported_event": passage,
        "reported_event_attributes": {"stance": "reported", "action": "회신하겠다고 약속했다"},
    }]}
    with pytest.raises(grounding.GroundingError, match="explicit promise"):
        grounding.validate_output(grounding.SourceWindow(17, 0, passage), fact_model._groundable(passage, output))


@pytest.mark.parametrize(("passage", "action", "stance", "expected"), [
    ("The sky appears blue.", "appears blue", "reported", 0),
    ("하늘은 파랗게 보인다.", "파랗게 보인다", "reported", 0),
    ("Did Rowan sign the form?", "sign the form", "reported", 0),
    ("Rowan might sign the form.", "might sign the form", "reported", 0),
    ("Rowan signed the form.", "signed the form", "denied", 0),
    ("Rowan signed the form.", "signed the form", "reported", 1),
    ("수빈은 5월 6일에 수정 주문서를 제출하였다.", "제출하였다", "reported", 1),
])
def test_embedded_predictions_require_a_supported_assertion(monkeypatch, passage, action, stance, expected):
    import json

    from caseorg_core.ai.services import embedded, local_settings

    monkeypatch.setattr(local_settings, "enabled", lambda key: key == "facts")
    monkeypatch.setattr(embedded, "available", lambda: True)
    monkeypatch.setattr(fact_fields, "literal_event", lambda text: None)
    output = {"extractions": [{
        "reported_event": passage,
        "reported_event_attributes": {"stance": stance, "action": action},
    }]}
    monkeypatch.setattr(embedded, "complete", lambda messages: json.dumps(output))
    assert len(fact_model.EmbeddedFacts().extract(passage)["claims"]) == expected


@pytest.mark.parametrize(("passage", "quote"), [
    ("Rowan did not sign the form.", "sign the form"),
    ("If the keys arrive, Rowan signed the form.", "Rowan signed the form."),
    ("열쇠가 도착하면, 서윤은 보고서를 제출했다.", "서윤은 보고서를 제출했다."),
])
def test_embedded_candidates_cannot_drop_an_adjacent_qualification(passage, quote):
    evidence_start = passage.index(quote)
    output = {"schema": grounding.SCHEMA, "claims": [{
        "kind": "reported_event", "stance": "reported",
        "evidence": {"start": evidence_start, "end": evidence_start + len(quote), "text": quote},
        "fields": {"action": {"text": quote}},
    }]}
    assert not fact_fields.embedded_candidates(passage, output)["claims"]
