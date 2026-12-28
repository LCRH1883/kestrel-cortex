"""CF8 text operators: AND, OR, NOT, brackets, phrases, word*, "a b"~N (search.operators.boolean)."""

import pytest

from caseorg_core.drafts.testing import client_for, make_text_source, seed_evidence, setup_proceedings

from . import operators

boolean = operators.boolean


def tsq(q):
    bq, _, note = boolean(q)
    assert note is None, note
    return bq.tsquery


# ------------------------------------------------------------------ parser (no database)


def test_plain_words_and_single_phrase_keep_ordinary_search():
    assert boolean("still pending") == (None, "still pending", None)
    assert boolean('"refer the complaint"') == (None, '"refer the complaint"', None)
    assert boolean("cats and dogs or mice")[0] is None  # lowercase words are plain words


def test_precedence_not_then_and_then_or():
    assert tsq("a OR b AND c") == "(a | (b & c))"
    assert tsq("a b OR c") == "((a & b) | c)"  # adjacent words are and-ed
    assert tsq("NOT a AND b") == "(!a & b)"
    assert tsq("(a OR b) NOT c") == "((a | b) & !c)"
    assert tsq("NOT NOT a OR b") == "(!!a | b)"


def test_phrases_wildcards_and_case_folding():
    assert tsq('"Still Pending" OR approv*') == "((still <-> pending) | approv:*)"
    assert tsq('"approval req*" x') == "((approval <-> req:*) & x)"
    assert tsq("e-mail AND x") == "((e <-> mail) & x)"  # punctuation splits into an adjacent phrase


def test_proximity_either_order_within_n():
    q = tsq('"approval pending"~2')
    assert q == ("((approval <1> pending | pending <1> approval | approval <2> pending | pending <2> approval))")
    bq, _, _ = boolean('"approval pending"~2')
    assert bq.matches("pending the approval")
    assert bq.matches("approval is pending")
    assert not bq.matches("approval request is still pending")
    big, _, _ = boolean('"a b"~500')
    assert "<10>" in big.tsquery and "<11>" not in big.tsquery  # capped


def test_python_evaluator_matches_tsquery_meaning():
    bq, _, _ = boolean('(approval OR consent) AND "still pending" NOT withdrawn')
    assert bq.terms == ["approval", "consent", "still", "pending"]
    assert bq.matches("The approval request is still pending.")
    assert bq.matches("Consent still pending")
    assert not bq.matches("Approval still pending, now withdrawn")
    assert not bq.matches("Approval pending still")
    star, _, _ = boolean("approv* NOT pending")
    assert star.matches("Approved yesterday") and not star.matches("approval pending")


@pytest.mark.parametrize("q, reason", [
    ("(a OR b", "a bracket is not closed"),
    ("a OR b)", "a closing bracket has no opening bracket"),
    ('"a b', "a quote is not closed"),
    ("a AND", "the query ends with an operator"),
    ("OR a", "OR needs a word on each side"),
    ("a AND OR b", "OR needs a word on each side"),
    ("()", "a bracket is empty or out of place"),
    ("NOT a", "there is nothing to look for outside NOT"),
    ('"a b"~0', "a distance after ~ must be 1 or more"),
])
def test_bad_input_falls_back_to_plain_words_with_a_note(q, reason):
    bq, text, note = boolean(q)
    assert bq is None and reason in note and note.endswith("searched the plain words.")
    assert not any(ch in text for ch in '()"~') and "AND" not in text.split() and "OR" not in text.split()


# ------------------------------------------------------------------ API


@pytest.fixture
def client(db, monkeypatch):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    from caseorg_core.cases.models import Proceeding

    make_text_source(u, Proceeding.objects.get(code="C1"), "EV-0700",
                     ["Consent was withdrawn on Friday.", "The approver signed the consent form."])
    return client_for(u)


def find(client, q, **params):
    resp = client.get("/api/proceedings/C1/search", {"q": q, "kinds": "evidence_passage", **params})
    assert resp.status_code == 200, resp.content
    return resp.json()


def pages(body):
    return {(r["label"], r["page"]) for r in body["results"] if r["kind"] == "evidence_passage"}


def test_search_api_runs_boolean_operators_as_tsquery(client):
    body = find(client, "consent NOT withdrawn")
    assert body["text_query"] == "(consent & !withdrawn)" and "operators" in body["effective_modes"]
    assert pages(body) == {("EV-0700", 2)}
    assert pages(find(client, "withdrawn OR approver")) == {("EV-0700", 1), ("EV-0700", 2)}
    assert ("EV-0700", 2) in pages(find(client, "approv* AND form"))
    assert pages(find(client, '"signed consent"~2')) == {("EV-0700", 2)}
    assert pages(find(client, '"signed consent"~1')) == set()
    assert ("EV-0042", 5) in pages(find(client, '"still pending" OR nothingmatches'))
    hit = find(client, "consent NOT withdrawn")["results"][0]
    assert "consent" in [hit["excerpt"][s:e].lower() for s, e in hit["highlights"]]


def test_search_api_bad_operators_search_plain_words_with_notice(client):
    body = find(client, "(still pending")
    assert body["text_query"] is None
    assert "a bracket is not closed" in body["notice"]
    assert ("EV-0042", 5) in pages(body)


def test_boolean_query_never_reaches_another_cases_sources(client):
    for code in ("C1", "C2"):
        resp = client.get(f"/api/proceedings/{code}/search", {"q": "balcony OR membrane"})
        assert "EV-0901" not in str(resp.json()["results"])


@pytest.mark.parametrize("raw", [
    "invoice OR buyer” NOT vendor", '"invoice paid"~-3', '"invoice paid"~bad', '"invoice paid"~3oops',
    'cost AND ""', 'payment OR “”', '"signed form"~', '"paid"~3',
])
def test_unreadable_operator_does_not_silently_drop_a_term(raw):
    bq, _, notice = boolean(raw)
    assert bq is None and notice and "plain words" in notice


def test_double_negation_keeps_positive_terms_for_highlighting_and_lookup():
    query, _, notice = boolean("NOT NOT receipt")
    assert not notice and query.terms == ["receipt"] and query.matches("receipt")
    assert not query.matches("invoice")
    nested, _, _ = boolean("NOT (order OR NOT delivery) AND posted")
    assert nested.terms == ["delivery", "posted"]
    assert nested.matches("delivery posted") and not nested.matches("order posted")
