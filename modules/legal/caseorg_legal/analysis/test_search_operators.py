"""``person:``, ``date:``, ``element:``, ``pattern:``, ``relation:``, ``has:shared-source`` and ``binder:``/``page:``.

Uses the synthetic X1/X2 world of ``test_ai_tools`` (EV-SEAL is sealed in X1, so nothing about it may ever show).
"""

from datetime import date, datetime

import pytest
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, ClaimParty, Party, PartyIdentifier, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant
from caseorg_core.correspondence.services.ingest import AREA
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.search import service
from caseorg_legal.arguments.models import Argument, ArgumentEvidence, EvidenceUse
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf

from .models import (
    ElementProposition, FactualProposition, GraphSuggestion, LegalElement, PatternHypothesis, PatternMember,
    SourceOriginGroup, SourceOriginMember,
)
from .test_ai_tools import _source, w  # noqa: F401 - pytest fixture


def run(w, q, **kw):  # noqa: F811
    return service.search(w["user"], kw.pop("proceeding", w["x1"]), q, limit=100, **kw)


def keys(res, kind=None):
    return {r["key"] for r in res["results"] if kind in (None, r["kind"])}


def item_key(anchor):
    return f"item:{anchor.version.evidence_item_id}"


def pages(version, texts, run_number=1):
    reading = ExtractionRun.objects.create(version=version, generation=run_number, profile="synthetic", status="ready")
    from caseorg_core.extraction.pdf import normalize_for_search

    return [SourceBlock.objects.create(run=reading, block_key=f"p{n}", order=n, page=n, block_type="paragraph",
                                       text=text, search_text=normalize_for_search(text))
            for n, text in enumerate(texts, start=1)]


@pytest.fixture
def ow(w):  # noqa: F811 - fixture reuse
    """The shared world plus readable text: EV-OPEN and EV-SEAL say the same thing on page 5."""
    texts = ["one", "two", "three", "four", "Access was suspended by notice", "Access restored later"]
    w["open_blocks"] = pages(w["open_a"].version, texts)
    w["open2_blocks"] = pages(w["open2_a"].version, ["Access minutes of the site meeting"])
    w["seal_blocks"] = pages(w["seal_a"].version, texts)
    w["p1"] = FactualProposition.objects.get(local_id="P1")
    return w


def same_answer(w, hidden: str, missing: str, hidden_name: str, missing_name: str):  # noqa: F811
    a, b = run(w, hidden), run(w, missing)
    assert a["total"] == b["total"] == 0 and a["counts"] == b["counts"] == {}
    assert a["notice"].replace(hidden_name, "X") == b["notice"].replace(missing_name, "X")


# ------------------------------------------------------------------ person:


def test_person_finds_events_allegations_and_aliases(ow):
    lee = ow["lee"].party
    res = run(ow, 'person:"Pat Lee"')
    assert {f"person:{lee.id}", f"event:{ow['e1'].id}", f"claim:{ow['a1'].id}"} <= keys(res)
    assert f"event:{ow['e3'].id}" not in keys(res) and res["notice"] is None
    assert keys(run(ow, "person:lee")) == keys(res)  # part of the name
    PartyIdentifier.objects.create(party=lee, kind="alias", value="Patty L")
    PartyIdentifier.objects.create(party=lee, kind="alias", value="Guessed Name", source="ai")
    assert keys(run(ow, 'person:"patty l"')) == keys(res)
    assert run(ow, 'person:"Guessed Name"')["total"] == 0  # an unchecked AI alias does not count
    assert keys(run(ow, 'person:"Pat Lee" kind:event claim:A1')) == {f"event:{ow['e1'].id}"}


def test_person_of_another_case_and_hidden_accounts_say_nothing(ow):
    other = Party.objects.create(name="Robin Elsewhere", kind="person")
    ProceedingParty.objects.create(proceeding=ow["x2"], party=other, role="defendant", side="opposing")
    EventRole.objects.create(event=ow["ex"], party=other, role="actor")
    same_answer(ow, 'person:"Robin Elsewhere"', 'person:"Nobody Known"', "Robin Elsewhere", "Nobody Known")
    # A person of this case whose only account rests on a sealed source: the event is not given away.
    quiet = Party.objects.create(name="Quinn Quiet", kind="person")
    ProceedingParty.objects.create(proceeding=ow["x1"], party=quiet, role="witness", side="neutral")
    EventAccount.objects.filter(event=ow["e3"], anchor=ow["seal_a"]).update(party=quiet)
    assert keys(run(ow, "person:quinn")) == {f"person:{quiet.id}"}


def test_several_people_are_named_and_groups_count(ow):
    sam = Party.objects.create(name="Sam Lee", kind="person")
    pp = ProceedingParty.objects.create(proceeding=ow["x1"], party=sam, role="defendant", side="opposing")
    ClaimParty.objects.create(claim=ow["a1"], relation="against", party=pp)
    res = run(ow, "person:lee kind:claim")
    assert "Pat Lee, Sam Lee" in res["notice"] and keys(res) == {f"claim:{ow['a1'].id}"}
    assert run(ow, 'person:"Sam Lee"')["notice"] is None
    assert keys(run(ow, 'person:"Pat Lee" person:"Sam Lee"')) == {f"claim:{ow['a1'].id}"}


@pytest.fixture
def mail(ow):
    """A visible and a revoked message from Pat Lee, on 2 June 2024."""
    out = {}
    for name in ("shown", "revoked"):
        item, acq, anchor = _source(ow["user"], f"COR-{name}", [ow["x1"]], "x")
        item.area = AREA
        item.save(update_fields=["area"])
        message = Correspondence.objects.create(
            evidence_item=item, type="letter", subject=f"Letter {name}",
            sent_at=timezone.make_aware(datetime(2024, 6, 2, 23, 30)))
        CorrespondenceParticipant.objects.create(correspondence=message, role="from", display_name="P. Lee",
                                                 party=ow["lee"].party)
        pages(anchor.version, ["The parcel was returned", "Second page about invoices"])
        out[name] = message
    UseGrant.objects.filter(acquisition__evidence_item=out["revoked"].evidence_item).update(status="revoked")
    return out


def test_person_and_date_reach_messages_and_their_text(ow, mail):
    shown = f"correspondence:{mail['shown'].id}"
    res = run(ow, "person:lee kind:correspondence")
    assert keys(res) == {shown} and res["counts"] == {"correspondence": 1}
    assert "not confirmed" in res["results"][0]["filter_note"]
    CorrespondenceParticipant.objects.update(party_verified=True)
    assert "filter_note" not in run(ow, "person:lee kind:correspondence")["results"][0]
    # Listed once, as the message, not again as its evidence item.
    res = run(ow, "date:2024-06-02")
    assert keys(res) == {shown} and res["total"] == 1
    assert run(ow, "date:2024-06-03")["total"] == 0
    for query in ("parcel date:2024-06", 'parcel person:"Pat Lee"', "parcel after:2024-06-02 before:2024-06"):
        found = run(ow, query)
        assert {r["label"] for r in found["results"] if r["kind"] == "evidence_passage"} == {"COR-shown"}, query
        assert "COR-revoked" not in str(found)
    assert run(ow, "parcel date:2023")["total"] == 0
    # Words that only leave something out keep the filter's meaning.
    assert keys(run(ow, "date:2024-06 NOT invoices")) == set()
    assert keys(run(ow, "date:2024-06 NOT dragons")) == {shown}
    assert shown not in keys(run(ow, "date:2024-06..2024-07 -person:lee"))


def test_chat_messages_one_by_one(ow):
    from caseorg_core.chats.models import ChatMessage, ChatScope, ChatSource

    item, _acq, anchor = _source(ow["user"], "EV-CHAT", [ow["x1"]], "x")
    version = anchor.version
    version.kind = "chat"
    version.save(update_fields=["kind"])
    blocks = pages(version, ["Parcel one", "Parcel two", "Parcel three"])
    source = ChatSource.objects.create(version=version, current_run=blocks[0].run, status="ready", created_by=ow["user"])
    source.mappings.create(name="Leeroy", party=ow["lee"].party, updated_by=ow["user"])
    for n, (sender, day) in enumerate([("Leeroy", 1), ("Someone", 2), ("Leeroy", 3)], start=1):
        ChatMessage.objects.create(run=blocks[0].run, block=blocks[n - 1], seq=n, sender=sender, body_text="x",
                                   line_start=n, line_end=n, byte_start=n, byte_end=n + 1,
                                   sent_at=timezone.make_aware(datetime(2021, 7, day, 12)))

    def found(query):
        res = run(ow, query, kinds=["evidence_passage"])
        return {int(r["key"].removeprefix("block:")) for r in res["results"]}

    one, two, three = (b.id for b in blocks)
    assert found("parcel person:lee") == {one, three}
    assert found("parcel -person:lee") == {two}
    assert found("parcel date:2021-07-02..") == {two, three}
    assert found("parcel person:lee date:2021-07-01") == {one}
    assert keys(run(ow, "date:2021-07-03")) == {f"item:{item.id}"}
    ChatSource.objects.update(clock_offset_seconds=86400)
    assert found("parcel date:2021-07-02") == {one}
    assert found("parcel after:0001 before:9999") == {one, two, three}
    for offset in (7 * 86400, -7 * 86400):
        ChatSource.objects.update(clock_offset_seconds=offset)
        assert found("parcel after:0001-01-02 before:9999-12-30") == {one, two, three}
        assert found("parcel date:0001-01-02") == set()
        assert found("parcel date:9999-12-30") == set()
    ChatSource.objects.update(clock_offset_seconds=0)
    # A stretch left out of this case is never found, listed or counted.
    ChatScope.objects.create(proceeding=ow["x1"], mode="exclude", start=timezone.make_aware(datetime(2021, 7, 3)),
                             name="Later", created_by=ow["user"])
    assert found("parcel person:lee") == {one}
    assert run(ow, "date:2021-07-03")["total"] == 0


# ------------------------------------------------------------------ date:


def events(res):
    return keys(res, "event")


def test_dates_days_months_years_and_ranges(ow):
    e1, e2, e3 = (f"event:{ow[k].id}" for k in ("e1", "e2", "e3"))
    month = Event.objects.create(description="Sometime in May", precision="month", date_start=date(2024, 5, 1),
                                 created_by=ow["user"])
    year = Event.objects.create(description="During 2023", precision="year", date_start=date(2023, 1, 1),
                                created_by=ow["user"])
    unknown = Event.objects.create(description="No date", precision="unknown", created_by=ow["user"])
    for event in (month, year, unknown):
        EventLink.objects.create(event=event, proceeding=ow["x1"])
    may, y23 = f"event:{month.id}", f"event:{year.id}"
    for query, expected in {
        "date:2024-05-03": {e2, may}, "date:2024-05": {e1, e2, e3, may}, "date:2024": {e1, e2, e3, may},
        "date:2023-07": {y23}, "date:2024-05-02..2024-05-09": {e2, may}, "date:2024-05-10..": {e3, may},
        "date:..2023": {y23}, "after:2024-05-10": {e3, may}, "before:2024-05-01": {e1, may, y23},
        "after:2024-05-02 before:2024-05-09": {e2, may}, "date:occurrence after:2024-05-10": {e3, may},
        "date:occurrence": {e1, e2, e3, may, y23}, "date:2024-05 -date:2024-05-03": {e1, e3},
    }.items():
        res = run(ow, query)
        assert events(res) == expected, query
        assert f"event:{ow['ex'].id}" not in keys(res)


def test_date_statement_uses_shown_accounts_only(ow):
    EventAccount.objects.filter(event=ow["e1"], anchor=ow["open_a"]).update(recorded_on=date(2025, 1, 5))
    EventAccount.objects.filter(event=ow["e3"], anchor=ow["seal_a"]).update(recorded_on=date(2025, 1, 6))
    res = run(ow, "date:statement date:2025-01")
    assert keys(res) == {f"event:{ow['e1'].id}"} and res["total"] == 1
    assert run(ow, "date:2025-01")["total"] == 0


def test_document_dates_and_sealed_documents(ow):
    for anchor in (ow["open_a"], ow["seal_a"]):
        item = anchor.version.evidence_item
        item.document_date = date(2022, 2, 28)
        item.save(update_fields=["document_date"])
    res = run(ow, "date:2022-02")
    assert keys(res) == {item_key(ow["open_a"])} and res["counts"] == {"evidence_item": 1}
    assert keys(run(ow, "suspended date:2022", kinds=["evidence_passage"])) == {f"block:{ow['open_blocks'][4].id}"}


@pytest.mark.parametrize("query, words", [
    ("date:2024-13", "not a date"), ("date:yesterday", "not a date"), ("after:2024-02-30", "not a date"),
    ("date:2025..2024", "ends before it starts"), ("after:2025 before:2024", "no day in common"),
    ("date:..", "at least one side"), ("date:occurrence date:statement", "not both"),
    ("date:", "could not be read"), ('person: "Pat Lee"', "could not be read"), ('person:""', "needs a value"),
    ("relation:kinda", "Use one of: supports, contradicts"), ("page:4", "needs a binder"),
    ("person:lee OR suspended", "join words, not filters"), ("(person:lee suspended)", "join words, not filters"),
    ("-page:3 binder:x", "cannot be left out"), ("-person:nobodyatall suspended", "No person or organisation"),
    ("element:nothing", "No element nothing"), ("pattern:PAT-9", "No pattern PAT-9"), ("binder:none", "No binder none"),
])
def test_a_wrong_or_unknown_value_says_so_and_finds_nothing(ow, query, words):
    res = run(ow, f"access {query}")
    assert res["total"] == 0 and res["results"] == [] and words in res["notice"], res["notice"]


def test_quotes_keep_filter_names_as_words(ow):
    res = run(ow, '"date: person:"')
    assert res["operators"] == [] and res["notice"] is None
    assert keys(run(ow, "suspended AND person:lee AND kind:event")) == {f"event:{ow['e1'].id}"}


# ------------------------------------------------------------------ element:


def test_element_and_its_own_gaps(ow):
    res = run(ow, "element:causation")
    assert f"claim:{ow['a1'].id}" in keys(res) and f"proposition:{ow['p1'].id}" in keys(res)
    assert keys(run(ow, 'element:"causation of LOSS"')) == keys(res)
    assert "Causation of loss" in next(r for r in res["results"] if r["kind"] == "claim")["filter_note"]
    # A gap of another element does not make this one's allegation match.
    a2 = ClaimIssue.objects.create(proceeding=ow["x1"], local_id="A2", title="Second", advanced_by=ow["lee"])
    LegalElement.objects.create(claim=a2, label="Duty", order=1, created_by=ow["user"])
    both = run(ow, "element:duty has:gap")
    assert keys(both) == {f"claim:{a2.id}"}
    assert f"claim:{a2.id}" in keys(run(ow, "has:gap")) and f"claim:{a2.id}" not in keys(run(ow, "element:causation has:gap"))
    LegalElement.objects.filter(label="Duty").update(review_status="rejected")
    same_answer(ow, "element:duty", "element:nothing", "duty", "nothing")
    same_answer(ow, "element:causation case:X2", "element:nope case:X2", "causation", "nope")


# ------------------------------------------------------------------ relation:


def test_relation_with_a_claim_finds_contrary_evidence_and_arguments(ow):
    item2 = ow["open2_a"].version.evidence_item
    contrary = EvidenceUse.objects.create(
        proceeding=ow["x1"], claim=ow["a1"], evidence_item=item2, acquisition=item2.acquisitions.get(),
        anchor=ow["open2_a"], direction="contradicts", explanation="Minutes", author=ow["user"])
    seal = ow["seal_a"].version.evidence_item
    sealed = EvidenceUse.objects.create(
        proceeding=ow["x1"], claim=ow["a1"], evidence_item=seal, acquisition=seal.acquisitions.get(),
        anchor=ow["seal_a"], direction="contradicts", explanation="Order", author=ow["user"])
    shown = Argument.objects.create(proceeding=ow["x1"], claim=ow["a1"], side="opposing", title="No loss", author=ow["user"])
    hidden = Argument.objects.create(proceeding=ow["x1"], claim=ow["a1"], side="opposing", title="Other", author=ow["user"])
    ArgumentEvidence.objects.create(argument=shown, evidence_use=contrary, role="contradicts")
    ArgumentEvidence.objects.create(argument=hidden, evidence_use=sealed, role="contradicts")

    res = run(ow, "claim:A1 relation:contradicts")
    assert keys(res) == {f"item:{item2.id}", f"argument:{shown.id}"} and res["total"] == 2
    assert "EV-SEAL" not in str(res) and next(
        r for r in res["results"] if r["kind"] == "evidence_item")["filter_note"] == "Contradicts A1"
    assert keys(run(ow, "relation:contrary claim:A1")) == keys(res)
    supports = keys(run(ow, "claim:A1 relation:supports"))
    assert {item_key(ow["open_a"]), item_key(ow["priv_a"]), f"proposition:{ow['p1'].id}"} == supports
    assert item_key(ow["open_a"]) in keys(run(ow, "element:causation relation:supports"))
    # Free text reads the cited page only.
    assert keys(run(ow, "access relation:supports", kinds=["evidence_passage"])) == {f"block:{ow['open_blocks'][4].id}"}
    assert run(ow, "claim:A9 relation:contradicts")["notice"] == "No allegation A9 in this case."
    # Left out: everything of the claim but the contrary argument.
    rest = keys(run(ow, "claim:A1 -relation:contradicts"))
    assert f"argument:{shown.id}" not in rest and f"claim:{ow['a1'].id}" in rest


def test_relation_between_events_needs_every_source(ow):
    e2, e3 = f"event:{ow['e2'].id}", f"event:{ow['e3'].id}"
    res = run(ow, "relation:causes")
    assert keys(res) == {e2, e3} and "caused" in res["results"][0]["filter_note"]
    assert run(ow, "relation:causes claim:A1")["total"] == 0  # E1 is A1's event
    ClaimEvent.objects.create(claim=ow["a1"], event=ow["e3"])
    assert keys(run(ow, "relation:causes claim:A1")) == {e2, e3}
    ow["rel2"].sources.update(anchor=ow["seal_a"])
    same_answer(ow, "relation:causes", "relation:resulted-in", "causes", "resulted-in")
    EventRelation.objects.create(from_event=ow["e1"], to_event=ow["ex"], kind="resulted_in", created_by=ow["user"])
    assert run(ow, "relation:resulted-in")["total"] == 0  # the other end is in another case only


# ------------------------------------------------------------------ pattern:


def test_pattern_members_with_their_part_in_it(ow):
    pattern = PatternHypothesis.objects.create(proceeding=ow["x1"], local_id="PAT-1", label="Repeated suspension",
                                               proposition="Access is suspended after complaints", created_by=ow["user"])
    PatternMember.objects.create(pattern=pattern, event=ow["e1"], relation="reviewed", anchor=ow["open_a"], created_by=ow["user"])
    PatternMember.objects.create(pattern=pattern, incident=ow["inc"], relation="counterexample", created_by=ow["user"])
    PatternMember.objects.create(pattern=pattern, event=ow["ex"], relation="candidate", created_by=ow["user"])  # other case
    res = run(ow, "pattern:PAT-001")
    assert {r["key"]: r["filter_note"] for r in res["results"]} == {
        f"event:{ow['e1'].id}": "Reviewed instance in PAT-1", f"incident:{ow['inc'].id}": "Counterexample in PAT-1"}
    assert keys(run(ow, 'pattern:"repeated suspension" date:2024-05-01')) == {f"event:{ow['e1'].id}"}
    same_answer({**ow, "x1": ow["x2"]}, "pattern:PAT-1", "pattern:PAT-7", "PAT-1", "PAT-7")


# ------------------------------------------------------------------ has:shared-source


def test_shared_source_needs_a_decision_and_two_shown_items(ow):
    group = SourceOriginGroup.objects.create(proceeding=ow["x1"], local_id="SO1", label="Same memo", created_by=ow["user"])
    for anchor in (ow["open_a"], ow["open2_a"], ow["seal_a"]):
        SourceOriginMember.objects.create(group=group, evidence_item=anchor.version.evidence_item)
    pair = {item_key(ow["open_a"]), item_key(ow["open2_a"])}
    suggestion = GraphSuggestion.objects.create(
        proceeding=ow["x1"], local_id="SG1", kind="common_origin", status="proposed", created_by=ow["user"])
    assert run(ow, "has:shared-source")["total"] == 0  # only proposed
    suggestion.status, suggestion.accepted_kind, suggestion.accepted_id = "accepted", "origin_group", group.id
    suggestion.save()
    assert keys(run(ow, "has:shared-source")) == pair
    suggestion.delete()
    SourceOriginGroup.objects.update(review_status="reviewed")
    res = run(ow, "has:shared-source")
    assert keys(res) == pair and res["total"] == 2 and "SEAL" not in str(res)
    assert {r["filter_note"] for r in res["results"]} == {"SO1: same source as EV-OPEN", "SO1: same source as EV-OPEN2"}
    assert keys(run(ow, "minutes has:shared-source", kinds=["evidence_passage"])) == {f"block:{ow['open2_blocks'][0].id}"}
    # One shown member left: nothing hints at the sealed one.
    SourceOriginMember.objects.filter(evidence_item=ow["open2_a"].version.evidence_item).delete()
    assert run(ow, "has:shared-source")["total"] == 0
    SourceOriginGroup.objects.update(review_status="independent")
    assert run(ow, "has:shared-source")["total"] == 0


def test_shared_source_counts_the_same_file_held_twice(ow):
    a, b = ow["open_a"].version, ow["open2_a"].version
    DocumentVersion.objects.filter(id=b.id).update(blob=a.blob)
    b.evidence_item.acquisitions.update(blob=a.blob)
    res = run(ow, "has:shared-source")
    assert keys(res) == {item_key(ow["open_a"]), item_key(ow["open2_a"])}
    assert "Same file as EV-OPEN2" in {r["filter_note"] for r in res["results"]}


# ------------------------------------------------------------------ binder: page:


@pytest.fixture
def binder(ow):
    binder = Binder.objects.create(proceeding=ow["x1"], title="Trial binder")
    for number in (1, 2):
        edition = BinderEdition.objects.create(binder=binder, number=number)
        rows = [(1, "143", ow["open_a"].version, 5), (2, "144", ow["seal_a"].version, 5), (143, "", ow["open2_a"].version, 1)]
        for leaf, printed, version, page in rows[:3 if number == 1 else 2]:
            BinderLeaf.objects.create(edition=edition, volume=1, leaf=leaf, printed_label=printed, version=version, source_page=page)
    return binder


def test_binder_pages_show_edition_and_reading(ow, binder):
    res = run(ow, 'binder:"trial binder" page:143')
    assert res["counts"] == {"binder_location": 3, "evidence_item": 2}
    assert {r["binder_locations"][0]["edition"] for r in res["results"] if r["kind"] == "binder_location"} == {1, 2}
    assert keys(run(ow, 'binder:"Trial binder/2" page:143'), "evidence_item") == {item_key(ow["open_a"])}
    assert keys(run(ow, f"binder:{binder.id}/2 page:143"), "evidence_item") == {item_key(ow["open_a"])}
    # Only what is on that page is read, not the rest of the document.
    assert keys(run(ow, 'access binder:"Trial binder" page:143', kinds=["evidence_passage"])) == {
        f"block:{ow['open_blocks'][4].id}", f"block:{ow['open2_blocks'][0].id}"}
    whole = run(ow, 'binder:"Trial binder"')
    assert keys(whole) == {item_key(ow["open_a"]), item_key(ow["open2_a"])}
    assert keys(run(ow, 'binder:"Trial binder" has:gap relation:supports')) <= keys(whole)


def test_a_sealed_binder_page_reads_like_a_missing_one(ow, binder):
    same_answer(ow, 'binder:"Trial binder" page:144', 'binder:"Trial binder" page:900', "144", "900")
    same_answer({**ow, "x1": ow["x2"]}, 'binder:"Trial binder"', "binder:Nothing", "Trial binder", "Nothing")


# ------------------------------------------------------------------ links to other parts of a proposition


def test_rejected_links_and_propositions_stay_out(ow):
    ElementProposition.objects.update(review_status="rejected")
    assert f"proposition:{ow['p1'].id}" not in keys(run(ow, "element:causation"))
    assert run(ow, "relation:necessary")["total"] == 0
    ElementProposition.objects.update(review_status="reviewed", role="necessary")
    assert keys(run(ow, "relation:necessary")) == {f"proposition:{ow['p1'].id}"}
    FactualProposition.objects.update(review_status="rejected")
    assert run(ow, "relation:necessary")["total"] == 0
