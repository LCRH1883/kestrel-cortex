from datetime import date

from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.chronology.models import EventAccount, EventLink, EventRelation, RelationSource
from caseorg_core.documents.models import UseGrant
from caseorg_core.sync import registry
from caseorg_core.sync.export_scope import ExportScope

from .api_comparisons import diff_passages
from .models import StatementComparison
from .test_incidents import _acc, _event, _incident, _source, get, w  # noqa: F401

GROUPS = "/api/proceedings/I1/analysis/statement-comparisons"
CHAINS = "/api/proceedings/I1/analysis/incidents/{lid}/source-chain"

ROWS = CHAINS + "/rows"


def test_diff_reconstructs_exact_passages():
    original = "The work stopped on 12 May.\n"
    revised = "The work stopped on 13 May.\n"
    result = diff_passages(original, revised)
    assert "".join(row["left"] for row in result) == original
    assert "".join(row["right"] for row in result) == revised
    assert [row for row in result if row["kind"] != "equal"] == [
        {"kind": "replace", "left": "12", "right": "13"},
    ]


def test_long_passages_highlight_the_changed_span_and_keep_the_exact_text():
    prefix = "Earlier account. " * 600
    suffix = "\nEnd of statement."
    for old, new in [("12", "13"), ("", "added"), ("removed", ""), ("", "")]:
        left, right = prefix + old + suffix, prefix + new + suffix
        spans = diff_passages(left, right)
        assert "".join(s["left"] for s in spans) == left
        assert "".join(s["right"] for s in spans) == right
        assert any(s["kind"] != "equal" for s in spans) == (old != new)


def test_statement_group_is_scoped_and_rechecks_both_sources(w):
    client = w["client"]
    first = w["later_acc"]
    second_source = _source(w["user"], "EV-SECOND", [w["i1"]])
    second = _acc(w["user"], first.event, second_source)
    secret = EventAccount.objects.get(event=first.event, anchor=w["hidden"])
    choices = get(client, GROUPS + "/choices")
    assert {first.pk, second.pk} <= {row["id"] for row in choices["rows"]}
    assert secret.pk not in {row["id"] for row in choices["rows"]}

    post = {"title": "Date in dispute", "explanation": "Correction in the later statement", "accounts": [first.pk, secret.pk]}
    assert client.post(GROUPS, post, format="json").status_code == 400
    post["accounts"] = [first.pk, second.pk]
    created = client.post(GROUPS, post, format="json")
    assert created.status_code == 201, created.content
    path = GROUPS + f"/{created.json()['id']}"
    assert get(client, GROUPS) == [{"id": created.json()["id"], "title": post["title"]}]
    get(client, path.replace("/I1/", "/I2/"), 404)
    compared = get(client, path + f"?left={first.pk}&right={second.pk}")
    assert [str(first.pk), str(second.pk)] == compared["pair"]
    assert {row["quote"] for row in compared["rows"]} == {w["shared"].quote, second_source.quote}
    assert compared["changes"]
    group_id = created.json()["id"]
    through = StatementComparison.accounts.through
    member_ids = set(through.objects.filter(statementcomparison_id=group_id).values_list("pk", flat=True))
    assert registry.classify(StatementComparison) == registry.MUTABLE
    assert registry.classify(through) == registry.MUTABLE
    export = ExportScope(w["user"])
    assert export.allowed(StatementComparison, {group_id}) == {group_id}
    assert export.allowed(through, member_ids) == member_ids
    UseGrant.objects.filter(proceeding=w["i1"], acquisition__evidence_item=second_source.version.evidence_item).update(status="revoked")
    assert get(client, path) == {"unavailable": True}
    assert get(client, GROUPS) == []
    export = ExportScope(w["user"])
    assert not export.allowed(StatementComparison, {group_id})
    assert not export.allowed(through, member_ids)


def test_source_chains_scope_incidents_accounts_and_memberships(w):
    client = w["client"]
    hidden = EventRelation.objects.create(
        from_event=w["core1"], to_event=w["core2"], kind="causes", created_by=w["user"],
    )
    RelationSource.objects.create(relation=hidden, anchor=w["hidden"], created_by=w["user"])
    chains = get(client, CHAINS.format(lid="INC-1"))
    event = next(row for row in chains if row["event_id"] == w["core1"].pk)
    assert event["role_key"] == "core"
    assert {account["source"]["anchor_id"] for account in event["accounts"]} == {w["shared"].pk}
    assert len(event["accounts"]) == 2
    assert not event["relations"]
    contributing = next(row for row in chains if row["event_id"] == w["contrib"].pk)
    assert [edge["target_id"] for edge in contributing["relations"]] == [w["core1"].pk]
    get(client, CHAINS.format(lid="INC-7"), 404)
    EventLink.objects.filter(event=w["core1"], proceeding=w["i1"]).delete()
    assert w["core1"].pk not in {row["event_id"] for row in get(client, CHAINS.format(lid="INC-1"))}


def _pairs(rows):
    return {(r["left"], r["right"]): r for r in rows}


def test_chain_rows_pair_only_what_is_recorded(w):
    client, user, i1 = w["client"], w["user"], w["i1"]
    words = "Stop-work instruction given on site"  # the very words of core1, in another event with nothing in common
    alike = _event(user, words, [i1], date(2024, 3, 12))
    rival = _event(user, "No instruction was given", [i1], date(2024, 3, 26))
    same_page = _event(user, "Quote for the membrane", [i1], date(2024, 4, 1), precision="month")
    EventRelation.objects.create(from_event=rival, to_event=w["contrib"], kind="alternative_explanation", created_by=user)
    turned_down = EventRelation.objects.create(from_event=alike, to_event=w["ctx_before"], kind="alternative_explanation",
                                               review_status="rejected", created_by=user)
    _acc(user, same_page, w["shared"])
    _incident(user, i1, "INC-B", [(alike, "core"), (rival, "core"), (same_page, "core"), (w["aftermath"], "core")])

    rows = _pairs(get(client, ROWS.format(lid="INC-1") + "?against=INC-B"))
    paired = {key: r["because"] for key, r in rows.items() if None not in key}
    assert paired == {
        (w["aftermath"].pk, w["aftermath"].pk): "same_event",
        (w["contrib"].pk, rival.pk): "alternative",
        (w["core1"].pk, same_page.pk): "shared_passage",
    }
    assert rows[w["contrib"].pk, rival.pk]["date"] == "different_date"
    assert rows[w["contrib"].pk, rival.pk]["days_apart"] == 25
    assert rows[w["core1"].pk, same_page.pk]["page"] == "shared_passage"
    assert rows[None, alike.pk]["only"] == "right" and rows[w["ctx_before"].pk, None]["only"] == "left"
    assert turned_down.pk
    # The other way round it is the same pairing.
    back = _pairs(get(client, ROWS.format(lid="INC-B") + "?against=INC-1"))
    assert {(b, a) for a, b in back} == set(rows)
    get(client, ROWS.format(lid="INC-1") + "?against=INC-7", 404)


def test_chain_rows_without_another_incident_set_main_events_beside_competing_ones(w):
    rows = _pairs(get(w["client"], ROWS.format(lid="INC-1")))
    assert rows[None, w["competing"].pk]["only"] == "right"
    assert rows[w["core1"].pk, None]["only"] == "left"
    EventRelation.objects.create(from_event=w["competing"], to_event=w["core1"], kind="alternative_explanation",
                                 created_by=w["user"])
    rows = _pairs(get(w["client"], ROWS.format(lid="INC-1")))
    assert rows[w["core1"].pk, w["competing"].pk]["days_apart"] == 1


def test_a_hidden_source_pairs_nothing_and_is_not_mentioned(w):
    user, i1 = w["user"], w["i1"]
    other = _event(user, "Rests on the hidden passage", [i1], date(2024, 3, 12))
    _acc(user, other, w["hidden"])
    relation = EventRelation.objects.create(from_event=other, to_event=w["contrib"], kind="alternative_explanation",
                                            created_by=user)
    RelationSource.objects.create(relation=relation, anchor=w["hidden"], created_by=user)
    _incident(user, i1, "INC-H", [(other, "core")])
    rows = get(w["client"], ROWS.format(lid="INC-1") + "?against=INC-H")
    assert all(r["because"] is None for r in rows)
    assert next(r for r in rows if r["right"] == other.pk) == {
        "left": None, "right": other.pk, "because": None, "date": None, "days_apart": None, "hint": None,
        "file": None, "page": None, "only": "right"}


def test_chain_rows_do_not_ask_more_as_events_are_added(w):
    client, user, i1 = w["client"], w["user"], w["i1"]
    inc = _incident(user, i1, "INC-Q", [])

    def add(number):
        event = _event(user, f"Event {number}", [i1], date(2024, 6, number))
        _acc(user, event, _source(user, f"EV-Q{number}", [i1]))
        inc.memberships.create(event=event, role="core")
        EventRelation.objects.create(from_event=event, to_event=w["core2"], kind="alternative_explanation", created_by=user)

    def count():
        with CaptureQueriesContext(connection) as queries:
            get(client, ROWS.format(lid="INC-1") + "?against=INC-Q")
        return len(queries)

    add(1)
    first = count()
    for number in range(2, 9):
        add(number)
    assert count() == first
