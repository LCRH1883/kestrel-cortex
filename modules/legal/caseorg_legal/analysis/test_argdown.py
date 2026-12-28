"""Argdown exchange: export the visible proof projection as Argdown; import only as proposed suggestions.

Seeded C1 reasoning (seed_proof + seed_key_events): I1 <- joint {P1, P2}; I2 <- alternative {P4, P5}, context {A12's EV-0042
use}; I3 <- joint {I1, P6}; I4 <- joint {P2} citing sealed EV-0092 (hidden in C1); I5 <- joint {I4, P6} (hidden);
I6 <- joint {P6, P8}. Northgate's challenges: contrary premise on I1/P2, competing cause on I2, contrary premise on
I2/P4.
"""

import datetime as dt

import pytest

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import Argument

from . import seed as analysis_seed
from .models import FactualProposition, GraphSuggestion, InferenceChallenge, InferenceStep
from .services import argdown

EXPORT = "/api/proceedings/{code}/analysis/argdown"
IMPORT = "/api/proceedings/{code}/analysis/argdown/import"
GENERIC = {"detail": "No such record in this proceeding."}


@pytest.fixture
def aw(world):  # noqa: F811 - fixture reuse
    analysis_seed.seed(world["user"])
    return world


def _export(client, code="C1", **params):
    return client.get(EXPORT.format(code=code), params)


def _import(client, text, code="C1", **extra):
    return client.post(IMPORT.format(code=code), {"text": text, **extra}, format="json")


def _counts():
    return (InferenceStep.objects.count(), FactualProposition.objects.count(), InferenceChallenge.objects.count())


def test_export_claim_structure_and_never_hidden(aw):
    r = _export(aw["client"], claim="A12")
    assert r.status_code == 200
    assert r["Content-Type"].startswith("text/plain")
    assert r["Content-Disposition"] == 'attachment; filename="C1-claim-A12.argdown"'
    text = r.content.decode()
    assert text.startswith("===\n") and 'proceeding: "C1"' in text and 'scope: "claim A12"' in text
    assert argdown.NOTICE in text
    for step in ("<I1>:", "<I2>:", "<I3>:", "<I6>:"):
        assert step in text
    # Grouped premises survive: alternative and context groups are stated, not flattened.
    assert '(1) [P4] {group: "A", group_kind: "alternative"}' in text
    assert "Group A any one of: (1) or (2); Group B context only, not needed: (3)" in text
    assert 'group_kind: "context"' in text
    assert "Group A jointly required: (1) and (2)" in text
    # A chained step references the earlier step's conclusion statement.
    assert 'inference: "I1"' in text
    assert "(3) [A12]" in text
    # Challenges as attack (premise) and undercut (reasoning) relations; pinpoints as comment lines.
    assert "  -> [P2]" in text and "  _> <I2>" in text and "  -> [P4]" in text
    assert "// I1 authority: " in text and "(supporting)" in text
    assert "// I1 cites: EV-0042 p. 5 (supports)" in text
    # Never the hidden steps or the sealed source.
    for hidden in ("I4", "I5", "EV-0092", "note of the call", analysis_seed.EV0092_NOTE, analysis_seed.I4_REASONING,
                   analysis_seed.I5_REASONING):
        assert hidden not in text
    for word in ("proved", "proven", "wins", "fails"):
        assert word not in text.lower()


def test_export_is_deterministic(aw):
    c1 = aw["C1"]
    when = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc)
    a, name_a = argdown.export(c1, "claim", "A12", now=when)
    b, name_b = argdown.export(c1, "claim", "A12", now=when)
    assert a == b and name_a == name_b == "C1-claim-A12.argdown"
    assert 'exported: "2026-01-02T03:04:05+00:00"' in a


def test_export_inference_and_argument_scopes(aw):
    text = _export(aw["client"], inference="I3").content.decode()
    assert "<I3>:" in text and "<I1>:" in text and "<I2>:" not in text
    ours = Argument.objects.get(proceeding=aw["C1"], claim__local_id="A12", side="ours")
    r = _export(aw["client"], argument=ours.id)
    assert r.status_code == 200 and f"C1-argument-{ours.id}.argdown" in r["Content-Disposition"]
    assert "I4" not in r.content.decode()


def test_export_hidden_foreign_unknown_scope_is_generic_404(aw):
    client = aw["client"]
    c3_claim = aw["C3"].claims.order_by("id").first()
    other_arg = Argument.objects.create(proceeding=aw["C3"], claim=c3_claim, side="ours", title="Other case",
                                        author=aw["user"])
    for params in ({"inference": "I4"}, {"inference": "I5"}, {"inference": "I999"}, {"argument": other_arg.id},
                   {"claim": "NOPE"}, {"element": "999999"}):
        r = _export(client, **params)
        assert r.status_code == 404 and r.json() == GENERIC, params
    r = _export(client, code="ZZ", claim="A12")
    assert r.status_code == 404 and r.json() == GENERIC
    assert _export(client).status_code == 400
    assert _export(client, claim="A12", inference="I1").status_code == 400


def test_round_trip_proposes_suggestions_only(aw):
    client = aw["client"]
    text = _export(client, claim="A12").content.decode()
    before = _counts()
    preview = _import(client, text, dry_run=True)
    assert preview.status_code == 200 and preview.json()["dry_run"] is True
    assert [p["local_id"] for p in preview.json()["proposed"]] == [None] * 4
    assert GraphSuggestion.objects.filter(origin="import").count() == 0

    r = _import(client, text)
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["not_understood"] == []
    rows = body["proposed"]
    assert [p["kind"] for p in rows] == ["inference"] * 4
    assert all(p["created"] and p["citations_ok"] and p["problems"] == [] for p in rows)
    assert _counts() == before, "an import never creates reasoning steps, propositions or challenges"
    sgs = {s.local_id: s for s in GraphSuggestion.objects.filter(origin="import")}
    assert set(sgs) == {p["local_id"] for p in rows}
    assert {s.status for s in sgs.values()} == {"proposed"}
    by_title = {p["title"].split(">")[0].split("<")[1]: sgs[p["local_id"]] for p in rows}
    i2 = by_title["I2"].payload
    assert [(g["label"], g["kind"]) for g in i2["groups"]] == [("A", "alternative"), ("B", "context")]
    assert i2["groups"][0]["premises"] == [{"kind": "prop", "id": "P4"}, {"kind": "prop", "id": "P5"}]
    assert i2["groups"][1]["premises"][0]["kind"] == "use"
    i3 = by_title["I3"].payload
    assert i3["conclusion"] == {"kind": "claim", "id": "A12"}
    assert i3["groups"][0]["premises"][0]["kind"] == "inference" and i3["groups"][0]["premises"][0]["id"] == "I1"
    i1 = by_title["I1"]
    assert i1.payload["conclusion"]["kind"] == "element"
    ch1 = InferenceChallenge.objects.get(target__proceeding=aw["C1"], target__local_id="I1")
    assert any(f"<Challenge {ch1.id}>" in q and "attacks [P2]" in q for q in i1.unresolved_questions)
    assert any("undercuts the reasoning of <I2>" in q for q in by_title["I2"].unresolved_questions)

    # Importing the same text again proposes nothing new.
    again = _import(client, text).json()["proposed"]
    assert [p["created"] for p in again] == [False] * 4
    assert GraphSuggestion.objects.filter(origin="import").count() == 4


NEW_TEXT = """// a hand-written argument
<Gate>: The gate was locked, so the crew could not work.

(1) [Locked gate]: The site gate was locked on May 9, 2024.
(2) [P1]
----
(3) [A12]
  - <Gate key>: The contractor had a key.
"""


def test_new_statement_becomes_a_proposition_candidate(aw):
    client = aw["client"]
    before = _counts()
    body = _import(client, NEW_TEXT).json()
    kinds = [p["kind"] for p in body["proposed"]]
    assert kinds == ["proposition", "inference"]
    prop_sg, step_sg = (GraphSuggestion.objects.get(local_id=p["local_id"], proceeding=aw["C1"])
                        for p in body["proposed"])
    assert prop_sg.payload["text"] == "The site gate was locked on May 9, 2024."
    premises = step_sg.payload["groups"][0]["premises"]
    assert premises[0] == {"kind": "prop", "id": prop_sg.local_id}
    assert premises[1] == {"kind": "prop", "id": "P1"}
    assert step_sg.payload["reasoning"] == "The gate was locked, so the crew could not work."
    assert step_sg.problems and not body["proposed"][1]["problems"] == []
    assert any(f"prop:{prop_sg.local_id} until {prop_sg.local_id} is accepted" in q
               for q in step_sg.unresolved_questions)
    assert step_sg.problems[0]["code"] == "placeholder" and prop_sg.local_id in step_sg.problems[0]["message"]
    assert any("<Gate key>" in q and "attacks [A12]" in q for q in step_sg.unresolved_questions)
    assert _counts() == before


def test_hidden_and_unknown_references_get_the_same_problem(aw):
    text = "<H>\n\n(1) [I4]\n(2) [P1]\n----\n(3) [A12]\n\n<U>\n\n(1) [I999]\n(2) [P1]\n----\n(3) [A12]\n"
    rows = _import(aw["client"], text).json()["proposed"]
    msgs = [p["problems"][0]["message"] for p in rows]
    assert msgs == ["inference:I4 is not available to this proceeding.",
                    "inference:I999 is not available to this proceeding."]
    raw = str(rows)
    assert "EV-0092" not in raw and "Northgate" not in raw


def test_unknown_syntax_is_reported_not_guessed(aw):
    text = "\n".join([
        "Some prose that is not Argdown.",          # 1
        "* a markdown list item",                   # 2
        "[S]: a statement",                         # 3
        "<Rule twice>",                             # 4
        "",                                         # 5
        "(1) [P1]",                                 # 6
        "(2) [P2]",                                 # 7
        "----",                                     # 8
        "----",                                     # 9: an inference line needs its conclusion first
        "(3) [A12]",                                # 10
        "",                                         # 11
        "[T]: lonely",                              # 12
        "  + [S]",                                  # 13
        "+ [S]",                                    # 14
        "-- stray --",                              # 15
    ])
    body = _import(aw["client"], text).json()
    assert body["proposed"] == []
    lines = {x["line"] for x in body["not_understood"]}
    assert {1, 2, 9, 13, 14, 15} <= lines
    assert all(x["text"] and x["reason"] for x in body["not_understood"])
    assert GraphSuggestion.objects.filter(origin="import").count() == 0


def test_limits(aw):
    client = aw["client"]
    big = "// " + "x" * (argdown.MAX_BYTES + 10)
    r = _import(client, big)
    assert r.status_code == 400 and r.json()["code"] == "too_large"
    many = "\n\n".join(f"<A{i}>\n\n(1) [P1]\n----\n(2) [A12]" for i in range(argdown.MAX_ARGUMENTS + 1))
    r = _import(client, many)
    assert r.status_code == 400 and r.json()["code"] == "too_many"
    assert _import(client, "   ").status_code == 400
    assert _import(client, "x", dry_run="yes").status_code == 400
    assert _import(client, "x", extra=1).status_code == 400
    assert GraphSuggestion.objects.filter(origin="import").count() == 0
    r = _import(client, "<A>\n\n(1) [P1]\n----\n(2) [A12]", code="ZZ")
    assert r.status_code == 404 and r.json() == GENERIC


CHAIN_TEXT = """<Chain>: The gate was locked, so the crew stood idle, which delayed the work.

(1) [Locked gate]: The site gate was locked on May 9, 2024.
(2) [P1]
----
(3) [Crew idle]: The crew could not start work that morning.
(4) [P2]
-- The idle morning delayed the work --
(5) [A12]
  - <Gate key>: The contractor had a key.
"""


def test_chain_becomes_one_step_per_inference(aw):
    client = aw["client"]
    before = _counts()
    preview = _import(client, CHAIN_TEXT, dry_run=True).json()
    assert [p["kind"] for p in preview["proposed"]] == ["proposition", "proposition", "inference", "inference"]
    assert preview["not_understood"] == []
    body = _import(client, CHAIN_TEXT).json()
    assert body["not_understood"] == []
    rows = body["proposed"]
    assert [p["kind"] for p in rows] == ["proposition", "proposition", "inference", "inference"]
    gate, idle, step1, step2 = (GraphSuggestion.objects.get(proceeding=aw["C1"], local_id=p["local_id"]) for p in rows)
    assert (gate.payload["text"], idle.payload["text"]) == ("The site gate was locked on May 9, 2024.",
                                                           "The crew could not start work that morning.")
    # Step 1: (1), (2) -> intermediate conclusion (3), a new statement.
    assert step1.payload["conclusion"] == {"kind": "prop", "id": idle.local_id}
    assert step1.payload["groups"][0]["premises"] == [{"kind": "prop", "id": gate.local_id},
                                                      {"kind": "prop", "id": "P1"}]
    assert step1.payload["reasoning"].endswith("(inference 1 of 2)")
    # Step 2 relies on step 1 through its suggestion: inference:SG<n>, plus (4), concluding the claim.
    assert step2.payload["conclusion"] == {"kind": "claim", "id": "A12"}
    assert step2.payload["groups"][0]["premises"] == [{"kind": "inference", "id": step1.local_id},
                                                      {"kind": "prop", "id": "P2"}]
    assert step2.payload["reasoning"] == "The idle morning delayed the work"
    assert step1.idempotency_key.endswith(":1") and step2.idempotency_key.endswith(":2")
    assert any(f"inference:{step1.local_id} until {step1.local_id} is accepted" in q
               for q in step2.unresolved_questions)
    assert any("<Gate key>" in q for q in step2.unresolved_questions)
    assert not any("<Gate key>" in q for q in step1.unresolved_questions)
    assert [p["code"] for p in step2.problems] == ["placeholder"]
    assert step1.local_id in step2.problems[0]["message"]
    assert _counts() == before

    # Re-importing proposes nothing new; a dry run now names the existing suggestions.
    again = _import(client, CHAIN_TEXT).json()["proposed"]
    assert [p["created"] for p in again] == [False] * 4
    assert [p["local_id"] for p in again] == [p["local_id"] for p in rows]
    assert [p["local_id"] for p in _import(client, CHAIN_TEXT, dry_run=True).json()["proposed"]] == \
        [p["local_id"] for p in rows]
    assert GraphSuggestion.objects.filter(origin="import").count() == 4


def test_chain_uses_metadata_and_unused_statements():
    parsed = argdown.parse("<C>\n\n(1) [P1]\n(2) [P2]\n----\n(3) [P3]\n(4) [P4]\n-- next {uses: [1, 4]} --\n(5) [A12]\n")
    [a] = parsed.arguments
    assert [r.uses for r in a.rules] == [None, [1, 4]]
    assert argdown._premise_items(a, 0) == [0, 1] and argdown._premise_items(a, 1) == [0, 3]
    # Default: the statements since the previous inference line, its conclusion included.
    [b] = argdown.parse("<C>\n\n(1) [P1]\n----\n(2) [P2]\n(3) [P3]\n----\n(4) [A12]\n").arguments
    assert argdown._premise_items(b, 1) == [1, 2]
    bad = argdown.parse("<C>\n\n(1) [P1]\n-- x {uses: [7]} --\n(2) [A12]\n")
    assert bad.arguments == [] and "uses" in bad.not_understood[0]["reason"]
    dangling = argdown.parse("<C>\n\n(1) [P1]\n----\n(2) [P2]\n(3) [P3]\n")
    assert dangling.arguments == [] and dangling.not_understood[0]["line"] == 1


def test_chain_with_unused_intermediate_is_noted(aw):
    text = "<C>\n\n(1) [P1]\n----\n(2) [P3]\n(3) [P2]\n-- only (3) {uses: [3]} --\n(4) [A12]\n"
    rows = _import(aw["client"], text).json()["proposed"]
    assert [p["kind"] for p in rows] == ["inference", "inference"]
    last = GraphSuggestion.objects.get(proceeding=aw["C1"], local_id=rows[1]["local_id"])
    assert last.payload["groups"][0]["premises"] == [{"kind": "prop", "id": "P2"}]
    assert any("Statement (2) [P3] is not used" in q for q in last.unresolved_questions)


def test_chain_refused_as_a_whole_when_a_step_cannot_be_imported(aw):
    text = "<C>\n\n(1) [P1]\n----\n(2) [Use 5 · x]\n(3) [P2]\n----\n(4) [A12]\n"
    body = _import(aw["client"], text).json()
    assert body["proposed"] == []
    assert any("inference 1 of 2" in x["text"] and "conclusion must be" in x["reason"] for x in body["not_understood"])
    assert GraphSuggestion.objects.filter(origin="import").count() == 0


def test_chain_hidden_and_unknown_references_keep_the_generic_problem(aw):
    text = "<C>\n\n(1) [I4]\n----\n(2) [P3]\n(3) [I999]\n----\n(4) [A12]\n"
    rows = _import(aw["client"], text).json()["proposed"]
    assert [p["kind"] for p in rows] == ["inference", "inference"]
    assert [p["message"] for p in rows[0]["problems"]] == ["inference:I4 is not available to this proceeding."]
    msgs = [p["message"] for p in rows[1]["problems"]]
    assert "inference:I999 is not available to this proceeding." in msgs
    assert any(rows[0]["local_id"] in m for m in msgs)  # the placeholder names its own suggestion
    raw = str(rows)
    assert "EV-0092" not in raw and "Northgate" not in raw


def test_chain_counts_each_inference_towards_the_limit(aw):
    steps = argdown.MAX_ARGUMENTS + 1
    lines = ["<Long>", "", "(1) [P1]"]
    for i in range(steps):
        lines += ["----", f"({i + 2}) [P{(i % 5) + 2}]"]
    r = _import(aw["client"], "\n".join(lines))
    assert r.status_code == 400 and r.json()["code"] == "too_many" and "reasoning steps" in r.json()["detail"]
    assert GraphSuggestion.objects.filter(origin="import").count() == 0


@pytest.mark.parametrize("metadata", [
    "{uses: [-1]}", "{uses: [1, 1]}", "{uses: [1.2]}", "{uses: [1, two]}",
    "{uses: [1], uses: [2]}", "{uses: [1}", "{uses: 1 or 2}", "{uses: []}", "{uses: [1] surprise}",
    "{uses: [" + "1" * 5000 + "]}",
], ids=["negative", "duplicate", "fraction", "word", "repeated field", "unclosed", "choice", "empty",
        "garbage", "oversized"])
def test_malformed_premise_selection_never_turns_into_a_different_link(metadata):
    result = argdown.parse(f"<Step>\n(1) [P1]\n(2) [P2]\n-- link {metadata} --\n(3) [A12]\n")
    assert result.arguments == []
    assert result.not_understood[0]["line"] == 4


def test_argdown_distinguishes_unclosed_comments_numbers_and_unnamed_statements():
    for value in ["(0) [P1]", "(1) [  ]", "(1) [P1", "(" + "1" * 5000 + ") [P1]"]:
        parsed = argdown.parse(f"<Proof>\r{value}\r----\r(2) [A12]\r")
        assert parsed.arguments == [] and parsed.not_understood[0]["line"] == 2
    parsed = argdown.parse("\ufeff<Proof>\n(1) [P1]\n----\n(2) [A12]\n<!-- unclosed\nmore")
    assert parsed.arguments[0].title == "Proof"
    assert [p["line"] for p in parsed.not_understood] == [5]


def test_conflicting_text_for_one_title_is_not_guessed(aw):
    text = ("[New]: Paid in January\n[New]: Paid in June\n<Step>\n(1) [New]\n----\n(2) [A12]\n"
            "<Safe>\n(1) [P1]\n----\n(2) [A12]\n")
    result = _import(aw["client"], text, dry_run=True).json()
    assert [r["line"] for r in result["proposed"]] == [7]
    assert any(r["line"] == 2 for r in result["not_understood"])
    r = _import(aw["client"], text + "\x00")
    assert r.status_code == 400 and r.json()["detail"]
