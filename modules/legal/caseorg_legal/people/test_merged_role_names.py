"""After two records of one person are merged, no screen, AI tool or new export shows the merged record's name where
its own role stayed behind; what was signed or sent keeps its words, and no row changes. Made-up data only."""

import json
from datetime import UTC, date, datetime

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, PartyIdentifier, Position, Proceeding, ProceedingParty
from caseorg_legal.analysis.models import (
    ElementProposition,
    FactualProposition,
    InferenceChallenge,
    InferenceStep,
    LegalElement,
    PropositionPosition,
)
from caseorg_legal.analysis.services import export_check, link_targets
from caseorg_legal.applications import services as applications
from caseorg_legal.applications.models import (
    Application,
    ApplicationRequest,
    CourtDetermination,
    OrderTerm,
    RequestResponsePosition,
)
from caseorg_legal.applications.requirements import case_requirements
from caseorg_legal.arguments.models import Argument
from caseorg_legal.arguments.services import arguments_for
from caseorg_legal.court_calendar import reply
from caseorg_legal.court_calendar.models import CourtDate
from caseorg_legal.court_calendar.sync import collect_court_events
from caseorg_legal.lawcite import memo
from caseorg_legal.register import correspondence_services as letters
from caseorg_legal.register import reconstruction, search_provider
from caseorg_legal.register import services as register
from caseorg_legal.register.correspondence_models import CorrespondenceEntry
from caseorg_legal.register.models import (
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentFiler,
    DocumentType,
    ProceduralEvent,
)

from .test_merged_roles import DOUBLE, KEPT, merged, role

pytestmark = pytest.mark.django_db

ROOT = "/api/proceedings/ROLE"
STORED = (ClaimIssue, Position, ProceedingParty, FactualProposition, PropositionPosition, LegalElement, InferenceStep,
          InferenceChallenge, Argument, Application, RequestResponsePosition, OrderTerm, CourtDate, DocumentFamily,
          DocumentFiler, ProceduralEvent, CorrespondenceEntry)


@pytest.fixture
def world():
    register.ensure_catalogue()
    user = get_user_model().objects.create_superuser("tester", password="a-long-test-password")
    case = Proceeding.objects.create(code="ROLE", label="Roles")
    double, kept = (role(case, name, "defendant", "opposing") for name in (DOUBLE, KEPT))
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Claim", advanced_by=double)
    api = APIClient()
    api.force_authenticate(user)
    return type("World", (), dict(user=user, case=case, double=double, kept=kept, claim=claim, api=api))


def rows():
    return [list(m.objects.order_by("pk").values()) for m in STORED]


def names_only_the_kept(value):
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    assert KEPT in text and DOUBLE not in text, text


def get(world, path):
    res = world.api.get(f"{ROOT}/{path}")
    assert res.status_code == 200, res.content
    return res.json()


@pytest.fixture
def reasoned(world):
    fact = FactualProposition.objects.create(proceeding=world.case, local_id="P1", text="Made up", created_by=world.user,
                                             advanced_by=world.double, review_status="accepted")
    element = LegalElement.objects.create(claim=world.claim, label="Duty", burden_party=world.double,
                                          created_by=world.user)
    ElementProposition.objects.create(claim=world.claim, element=element, proposition=fact, role="supports",
                                      created_by=world.user, review_status="accepted")
    PropositionPosition.objects.create(proposition=fact, party=world.double, stance="denies", created_by=world.user)
    Position.objects.create(claim=world.claim, party=world.double, stance="denies")
    argument = Argument.objects.create(proceeding=world.case, claim=world.claim, side="opposing", party=world.double,
                                       title="No duty", author=world.user)
    step = InferenceStep.objects.create(proceeding=world.case, local_id="I1", argument=argument, proponent=world.double,
                                        conclusion_element=element, reasoning="So it follows", created_by=world.user)
    InferenceChallenge.objects.create(proceeding=world.case, target=step, kind="undercut", by_proposition=fact,
                                      reasoning="It does not", proponent=world.double, created_by=world.user)
    return fact


@pytest.mark.parametrize("path", [
    "analysis/propositions", "analysis/propositions/P1", "claims/A1/elements", "analysis/inferences",
    "analysis/challenges", "analysis/proof?claim=A1", "analysis/argdown?claim=A1",
])
def test_the_reasoning_screens(world, reasoned, path):
    merged(world.user)
    before = rows()
    res = world.api.get(f"{ROOT}/{path}")
    assert res.status_code == 200, res.content
    names_only_the_kept(b"".join(res).decode() if res.streaming else res.content.decode())
    assert rows() == before


def test_a_pleading_read_for_suggestions_names_the_kept_and_stays_the_same_reading(world, reasoned):
    before = link_targets.read_claim_targets(world.case, claim_local_id="A1")
    assert DOUBLE in json.dumps(before, default=str)
    merged(world.user)
    after = link_targets.read_claim_targets(world.case, claim_local_id="A1")
    assert {"kind": "alias", "value": DOUBLE} in after["parties"][0]["identifiers"]
    for party in after["parties"]:
        names_only_the_kept([party["name"], party["short_name"]])
    names_only_the_kept([after["positions"], after["propositions"]])
    assert after["digest"] == before["digest"]


def test_the_parties_of_a_claim_read_for_suggestions(world, reasoned):
    PartyIdentifier.objects.create(party=world.double.party, kind="alias", value="Bobby", verified=True)
    merged(world.user)
    (party,) = link_targets.read_claim_targets(world.case, claim_local_id="A1")["parties"]
    assert (party["id"], party["name"]) == (world.kept.pk, KEPT)
    assert "Bobby" in [i["value"] for i in party["identifiers"]]


def test_arguments_memo_and_what_an_export_leaves_out(world, reasoned):
    merged(world.user)
    names_only_the_kept(arguments_for(world.case, world.user))
    names_only_the_kept(memo.build_pack(world.case, world.claim, user=world.user, destination="local").material)
    names_only_the_kept(export_check._positions(world.case, PropositionPosition.objects.values_list("id", flat=True)))


@pytest.fixture
def filed(world):
    """A document filed for both records of the person, with an event by the double."""
    family = DocumentFamily.objects.create(
        proceeding=world.case, display_label="Response", doc_type=DocumentType.objects.first(), home_class=1,
        created_by=world.user, party=world.double)
    DocumentFamilyVersion.objects.create(family=family, version_number=1, is_current=True, created_by=world.user)
    for party in (world.double, world.kept):
        DocumentFiler.objects.create(family=family, party=party)
    ProceduralEvent.objects.create(proceeding=world.case, family=family, event_kind="filed", actor=world.double,
                                   event_date=date(2026, 3, 2), recorded_by=world.user)
    return family


def test_the_register_names_the_filer_once_and_finds_it_by_either_id(world, filed):
    merged(world.user)
    before = rows()
    detail = register.get_family_detail(world.case, filed.pk)
    names_only_the_kept(detail)
    names_only_the_kept(register.list_register(world.case))
    names_only_the_kept(reconstruction.reconstruct_register_as_of(world.case, "2026-04-01", actor=world.user))
    hits = search_provider.search_case_documents(
        user=world.user, proceeding=world.case, query=KEPT, normalized=KEPT.lower(), limit=5)
    assert [hit["id"] for hit in hits] == [f"family-{filed.pk}"]
    for party in (world.double, world.kept):
        listed = json.dumps(register.list_register(world.case, party_id=party.pk), default=str)
        assert '"Response"' in listed
    assert rows() == before


def test_the_name_an_event_was_recorded_with_stays(world, filed):
    ProceduralEvent.objects.update(actor=None, actor_label=DOUBLE)
    merged(world.user)
    assert DOUBLE in json.dumps(register.get_family_detail(world.case, filed.pk), default=str)


@pytest.mark.parametrize("status, name", [("draft", KEPT), ("sent", DOUBLE)])
def test_a_draft_letter_names_the_kept_and_a_sent_one_keeps_its_words(world, status, name):
    entry = CorrespondenceEntry.objects.create(
        proceeding=world.case, subject="Made up", status=status, direction="outgoing", created_by=world.user,
        to_entries=[{"kind": "party", "id": world.double.pk, "name": DOUBLE}])
    merged(world.user)
    before = rows()
    assert [p["name"] for p in letters.get_correspondence_entry(world.case, entry.pk)["to_entries"]] == [name]
    assert rows() == before


def test_a_name_typed_for_one_draft_stays(world):
    entry = CorrespondenceEntry.objects.create(
        proceeding=world.case, subject="Made up", status="draft", direction="outgoing", created_by=world.user,
        to_entries=[{"kind": "party", "id": world.double.pk, "name": "The tenant"}])
    merged(world.user)
    assert letters.get_correspondence_entry(world.case, entry.pk)["to_entries"][0]["name"] == "The tenant"


def test_applications_and_what_orders_require(world):
    app = Application.objects.create(proceeding=world.case, title="Motion", applicant=world.double, created_by=world.user)
    app.respondents.set([world.double, world.kept])
    request = ApplicationRequest.objects.create(application=app, summary="Costs")
    answer = RequestResponsePosition.objects.create(request=request, respondent=world.double, stance="opposed")
    order = CourtDetermination.objects.create(application=app, pronounced_on=date(2026, 3, 2),
                                              summary="Granted", created_by=world.user)
    OrderTerm.objects.create(determination=order, exact_text="Pay costs", party_bound=world.double,
                             due_date=date(2026, 5, 1))
    merged(world.user)
    before = rows()
    detail = applications.get_application_detail(world.case, app.pk)
    names_only_the_kept(detail)
    names_only_the_kept(applications.list_applications(world.case))
    names_only_the_kept(case_requirements(world.case))
    (shown,) = detail["requests"][0]["positions"]
    # The id is the recorded one, so changing the answer changes this answer.
    assert (shown["respondent_id"], shown["respondent_name"]) == (world.double.pk, KEPT)
    assert rows() == before
    applications.upsert_position(request, {"respondent_id": shown["respondent_id"], "stance": "consents"})
    assert list(RequestResponsePosition.objects.values_list("pk", "stance")) == [(answer.pk, "consents")]


def test_a_reply_date_and_the_calendar_it_is_sent_to(world, filed):
    made, own = (CourtDate.objects.create(
        proceeding=world.case, title=title, kind="deadline", start_at=datetime(2027, 1, 6, 17, tzinfo=UTC),
        reply_to=filed, reply_party=world.double, created_by=world.user)
        for title in (reply.title_for(world.double), "My own title"))
    merged(world.user)
    before = rows()
    listed = get(world, "court-dates")
    names_only_the_kept(listed)
    assert {d["id"]: d["title"] for d in listed["court_dates"]} == {
        made.pk: reply.title_for(world.kept), own.pk: "My own title"}
    assert not [e for e in collect_court_events(world.case) if DOUBLE in repr(e)]
    assert any(KEPT in repr(e) for e in collect_court_events(world.case))
    assert rows() == before


def test_the_pleadings_offered_for_claims(world, filed):
    DocumentFamily.objects.update(doc_type=DocumentType.objects.get(code="response_civil_claim"))
    merged(world.user)
    assert DOUBLE not in json.dumps(get(world, "pleadings"))


def test_a_long_list_needs_no_more_queries(world, reasoned, django_assert_max_num_queries):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    merged(world.user)
    with CaptureQueriesContext(connection) as one:
        get(world, "analysis/propositions")
    for n in range(2, 12):
        FactualProposition.objects.create(proceeding=world.case, local_id=f"P{n}", text="Made up",
                                          created_by=world.user, advanced_by=world.double)
    with django_assert_max_num_queries(len(one)):
        names_only_the_kept(get(world, "analysis/propositions"))
