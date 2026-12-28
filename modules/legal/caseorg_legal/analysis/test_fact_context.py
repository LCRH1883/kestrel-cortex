"""Only the permitted target can support a fact, even in a conversation."""

from datetime import timedelta

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatScope
from caseorg_core.chats.services import case_scope
from caseorg_core.chats.tests.test_api import VAN, client, process, source_for, upload, user  # noqa: F401
from caseorg_core.chats.tests.test_translations import CHAT
from caseorg_core.search import semantic

from .services import fact_fields, fact_grounding as grounding, fact_model, fact_sources
from .services.common import AnalysisError


def test_chat_scope_gap_and_revoked_context(client, user):
    uploaded = upload(client, CHAT, timezone=VAN, self_name="Sam Lee")
    source = source_for(uploaded["label"])
    run = process(source)
    case = Proceeding.objects.get(code="C1")
    first, second, third = run.chat_messages.order_by("seq")[:3]
    args = dict(version_id=source.version_id, block_id=third.block_id)
    before = fact_sources.read_window(user, case, **args)
    assert before.context == ((first.sender, "line 1"), (second.sender, "line 2"), (third.sender, None))
    assert before.window.text == "line 3"
    case_scope.add(case, user, mode=ChatScope.Mode.EXCLUDE, start=second.sent_at,
                   end=second.sent_at + timedelta(seconds=1))
    with pytest.raises(AnalysisError, match="changed"):
        fact_sources.validate_reply(user, case, before, {})
    assert fact_sources.read_window(user, case, **args).context == ((third.sender, None),)
    with pytest.raises(AnalysisError, match="not permitted"):
        fact_sources.read_window(user, case, version_id=source.version_id, block_id=second.block_id)
    ids = {w.block_id for page in semantic._pages(user, case) for w in page.windows.values()}
    assert third.block_id in ids and second.block_id not in ids


@pytest.mark.parametrize(("text", "field", "expected"), [
    ("She never signed the contract.", None, None),
    ("We didn't receive the documents.", "action", "didn't receive the documents"),
    ("어제 900,000원을 송금했습니다.", "amount", "900,000원"),
    ("저는 서류를 보내지 않았습니다.", "action", "서류를 보내지 않았습니다"),
    ("Did you send the money?", None, None),
    ("I didn't sign the contract, but my partner did.", None, None),
    ("If I didn't sign the lease, I might leave.", None, None),
])
def test_literal_only_standalone_declarations(text, field, expected):
    response = fact_fields.literal_event(text)
    if not field:
        assert response is None
        return
    result = fact_model._groundable(text, response)
    claim, = grounding.validate_output(grounding.SourceWindow(8, 20, text), result)
    span = claim.fields[field]
    assert span.text == text[span.start-20:span.end-20] == expected


def test_recover_only_explicit_fields_and_reject_dropped_negation():
    def complete(text, action, stance="reported"):
        return fact_fields.complete(text, "reported_event", {"action": action, "stance": stance})

    enriched = complete("We transferred £2,150 on 17 March.", "transferred £2,150")
    assert (enriched["actor"], enriched["amount"], enriched["date"]) == ("We", "£2,150", "17 March")
    ambiguous = "They paid $500 and $600."
    assert "amount" not in complete(ambiguous, "paid $500 and $600")
    assert "date" not in complete("I left on 3 May and returned on 5 May.", "left")
    assert complete("If it rains, we might leave.", "might leave", "hypothetical")["condition"] == "If it rains"
    with pytest.raises(grounding.GroundingError):
        complete("We did not sign the contract.", "sign the contract")


@pytest.mark.parametrize("supported", (True, False))
def test_schema_probe_is_synthetic_and_context_cannot_supply_quotes(monkeypatch, supported):
    sent = []

    def request(self, path, payload):
        sent.append(payload)
        if len(sent) == 1:
            if not supported:
                raise fact_model._NoStructuredOutput()
            return {}
        return {"model": fact_model.MODEL, "done_reason": "stop", "message": {"content":
            '{"extractions":[{"reported_event":"I left.","reported_event_attributes":'
            '{"stance":"reported","action":"left"}}]}'}}

    monkeypatch.setattr(fact_model.LocalFactModel, "_request", request)
    monkeypatch.setattr(fact_model, "_prompt", lambda text, context: str(context) + text)
    model = fact_model.LocalFactModel(1234)
    for _ in range(2):
        with pytest.raises(grounding.GroundingError):
            model.extract("Understood.", context=(("A", "I left."), ("B", None)))
    assert len(sent) == 3 and "Understood" not in str(sent[0])
    assert sent[0]["format"] == fact_fields.SCHEMA
    assert all(("format" in payload) == supported for payload in sent[1:])


def test_review_links_only_visible_opposing_accounts(user, settings, monkeypatch):
    from caseorg_core.citations.testing import make_source
    from caseorg_core.documents.models import UseGrant
    from .services import fact_chronology, fact_runs, suggestion_runs

    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    case = Proceeding.objects.get(code="C1")
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)

    def extract(self, text):
        denied = "not" in text
        fields = {"actor": "Lee", "action": "was not present" if denied else "was present",
                  "stance": "denied" if denied else "reported", "date": "8 June 2025"}
        return fact_model._groundable(text, {"extractions": [
            {"reported_event": text, "reported_event_attributes": fields}
        ]})

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", extract)
    for label, verb in [("EV-9410", "was"), ("EV-9411", "was not")]:
        text = f"Lee {verb} present on 8 June 2025."
        _, version, acquisition = make_source(user, case, label, [(text, "embedded")])
        run = fact_runs.start(case, user, label=label, version=version.number)
        suggestion_runs.execute(run.run_id)
    a, b = fact_chronology.pending(case, user)["results"]
    assert a["possible_conflicts"] == [b["id"]] and b["possible_conflicts"] == [a["id"]]
    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    remaining, = fact_chronology.pending(case, user)["results"]
    assert not remaining.get("possible_conflicts")


def test_literal_chat_run_records_rule_and_does_not_send_to_model(user, client, settings, monkeypatch):
    from .models import GraphSuggestion
    from .services import fact_runs, suggestion_runs

    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)
    monkeypatch.setattr(fact_model.LocalFactModel, "_request", lambda *a, **kw: pytest.fail("unexpected generation"))
    text = CHAT.splitlines()[0].replace("line 1", "We did not receive the files.")
    text += "\n" + CHAT.splitlines()[1].replace("line 2", "I did not send the files.") + "\n"
    uploaded = upload(client, text, timezone=VAN, self_name="Sam Lee")
    source = source_for(uploaded["label"])
    process(source)
    case = Proceeding.objects.get(code="C1")
    run = fact_runs.start(case, user, label=uploaded["label"], version=source.version.number)
    suggestion_runs.execute(run.run_id)
    proposals = GraphSuggestion.objects.filter(run_id=run.run_id)
    assert proposals.count() == 2
    assert all(p.origin == GraphSuggestion.Origin.RULE and not p.model_id for p in proposals)
    from .services import suggestions

    row = proposals.order_by("pk").first()
    detail = suggestions.detail(case, user, row.local_id)
    assert detail["fact"]["message_date"]["sender"] == "Sam Lee"
    sent = source.version.extraction_runs.get().chat_messages.get(seq=1).sent_at
    case_scope.add(case, user, mode=ChatScope.Mode.EXCLUDE, start=sent, end=sent + timedelta(seconds=1))
    assert suggestions.detail(case, user, row.local_id)["fact"] is None


def test_attributed_report_and_subjectless_return_reach_review_and_allow_continuation(
    user, client, settings, monkeypatch,
):
    from .models import GraphSuggestion
    from .services import fact_runs, suggestion_runs, suggestions

    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)
    monkeypatch.setattr(fact_model.LocalFactModel, "_request", lambda *a, **kw: pytest.fail("unexpected generation"))
    messages = [
        "We paid CAD 90 for storage.",
        "When asked about the missing paper, the caretaker said that the cabinet was locked.",
        "I did not get the receipt.",
        "4월 6일에 대여점으로 장비를 돌려줬어요.",
        "I never received the keys.",
    ]
    text = "".join(
        CHAT.splitlines()[i].replace(f"line {i + 1}", message) + "\n"
        for i, message in enumerate(messages)
    )
    uploaded = upload(client, text, timezone=VAN, self_name="Sam Lee")
    source = source_for(uploaded["label"])
    process(source)
    case = Proceeding.objects.get(code="C1")
    run = fact_runs.start(case, user, label=uploaded["label"], version=source.version.number)
    suggestion_runs.execute(run.run_id)
    run.refresh_from_db()
    assert (run.status, run.created_count) == ("done", 4)
    details = [suggestions.detail(case, user, p.local_id)
               for p in GraphSuggestion.objects.filter(run_id=run.run_id).order_by("pk")]
    assert [d["citations"][0]["quote"] for d in details] == messages[:4]
    report, handoff = details[1]["fact"], details[3]["fact"]
    assert report["stance"] == "alleged"
    assert report["fields"] == {
        "attribution": "the caretaker said", "actor": "the cabinet", "action": "was locked",
    }
    assert handoff["message_date"]["sender"] == "Alex Doe"
    assert handoff["fields"] == {"date": "4월 6일", "action": "대여점으로 장비를 돌려줬어요"}
    following = fact_runs.start(case, user, continue_run=run.run_id)
    suggestion_runs.execute(following.run_id)
    following.refresh_from_db()
    assert (following.status, following.created_count, following.scope["next"]) == ("done", 1, None)


def test_pending_accounts_group_cited_distinct_origins_and_drop_revoked_sources(user, settings, monkeypatch):
    from caseorg_core.citations.testing import make_source
    from caseorg_core.documents.models import UseGrant
    from .services import fact_chronology, fact_runs, suggestion_runs

    settings.CASEORG_FACT_OLLAMA_PORT = "11439"
    case = Proceeding.objects.get(code="C1")
    monkeypatch.setattr(fact_model.LocalFactModel, "check_model", lambda self: None)

    def extract(self, text):
        denied = "not" in text
        fields = {"actor": "Lee", "action": "was not present" if denied else "was present",
                  "stance": "denied" if denied else "reported", "date": "8 June 2025"}
        return fact_model._groundable(text, {"extractions": [
            {"reported_event": text, "reported_event_attributes": fields}
        ]})

    monkeypatch.setattr(fact_model.LocalFactModel, "extract", extract)
    registrations = [
        ("EV-9420", "Lee was present on 8 June 2025.", "original account"),
        ("EV-9421", "Lee was present on 8 June 2025.", "original account"),
        ("EV-9422", "Lee was present on 8 June 2025, according to this observation.", "separate observation"),
        ("EV-9423", "Lee was not present on 8 June 2025.", "opposing account"),
    ]
    acquisitions = []
    for label, text, source in registrations:
        _, version, acquisition = make_source(user, case, label, [(text, "embedded")], blob_seed=source)
        acquisitions.append(acquisition)
        run = fact_runs.start(case, user, label=label, version=version.number)
        suggestion_runs.execute(run.run_id)

    group, = fact_chronology.pending(case, user)["groups"]
    assert group["source_count"] == 3
    assert group["has_conflict"] and group["has_corroboration"]
    assert len(group["accounts"]) == 3
    assert {account["source"]["label"] for account in group["accounts"]} in (
        {"EV-9420", "EV-9422", "EV-9423"}, {"EV-9421", "EV-9422", "EV-9423"},
    )
    for account in group["accounts"]:
        assert account["source"]["quote"].startswith("Lee ")
        assert account["source"]["href"].startswith(f"/c/C1/read/{account['source']['label']}?v=1")
        assert "&anchor=" in account["source"]["href"]

    UseGrant.objects.filter(acquisition=acquisitions[-1]).update(status=UseGrant.Status.REVOKED)
    group, = fact_chronology.pending(case, user)["groups"]
    assert group["source_count"] == 2 and group["has_corroboration"] and not group["has_conflict"]
    assert "EV-9423" not in str(group)
    UseGrant.objects.filter(acquisition=acquisitions[-2]).update(status=UseGrant.Status.REVOKED)
    assert fact_chronology.pending(case, user)["groups"] == []
