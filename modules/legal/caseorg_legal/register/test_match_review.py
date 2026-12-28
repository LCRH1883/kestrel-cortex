"""An answer or a claim link must refer to the wording the reviewer actually saw."""

from datetime import date

import pytest

from caseorg_core.cases.models import ClaimIssue, Position
from caseorg_legal.intake import response

from .match_suggestions import _infer_stance, _resolve_para_ref
from .models import ParagraphAnchor, ParagraphClaimLink, ResponseMatch
from .services import record_procedural_event
from .test_pleading_history import Case
from .tests import api_client, api_user, two_proceedings  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def review(api_client, api_user, two_proceedings):  # noqa: F811
    case, _, filer, respondent, _ = two_proceedings
    world = Case(case, api_user, api_client)
    claim = world.family(party=filer)
    words = "The new terms " + ("on the delivery schedule " * 20) + "are agreed."
    base, targets = world.version(claim, 1, date(2025, 1, 2), [words, "The parcel arrived."], current=True)
    answer = world.family("Answer", code="response_civil_claim", related_family=claim, party=respondent)
    version, [source] = world.version(
        answer, 1, date(2025, 2, 2), ["The defendant denies paragraph 1 of Part 1."], current=True)
    world.url = f"/api/proceedings/{case.code}/documents"
    world.find = lambda: api_client.post(
        f"{world.url}/{answer.id}/versions/{version.id}/suggest-matches", {}, format="json").json()["suggestions"]
    world.apply = lambda data: api_client.post(f"{world.url}/match-response", data, format="json")
    world.payload = {"source_paragraph_ids": [targets[0].id], "responding_paragraph_id": source.id,
                     "responding_party_id": respondent.id, "stance": "denies"}
    return world, claim, base, targets, source


def test_apply_refuses_a_change_beyond_the_excerpt_or_a_different_target(review):
    world, _, _, targets, _ = review
    suggestion, = world.find()
    key = suggestion["review_key"]
    assert suggestion["target_passages"][0].endswith("…")
    assert world.apply({**world.payload, "review_key": key, "source_paragraph_ids": [targets[1].id]}).status_code == 400
    p = targets[0]
    p.corrected_text = p.text.replace("are agreed.", "were never agreed.")
    p.save()
    changed, = world.find()
    assert changed["target_passages"] == suggestion["target_passages"]
    assert changed["review_key"] != key
    result = world.apply({**world.payload, "review_key": key})
    assert result.status_code == 400 and "changed" in result.json()["detail"]
    assert not ResponseMatch.objects.exists() and not Position.objects.exists()
    assert world.apply({**world.payload, "review_key": changed["review_key"]}).status_code == 201


def test_ambiguous_part_and_conflicting_positions_need_individual_decisions(review):
    world, _, base, targets, source = review
    other = ParagraphAnchor.objects.create(family_version=base, part="Part 2", label="1", text="Costs.", created_by=world.user)
    source.corrected_text = "The defendant admits paragraph 1 and denies paragraph 2."
    source.save()
    rows = world.find()
    assert sorted(r["target_paragraph_ids"] for r in rows) == sorted([p.id] for p in [*targets, other])
    assert all("suggested_stance" not in row for row in rows)
    source.corrected_text = "The defendant denies paragraph 99. The parcel arrived."
    source.save()
    assert not world.find()  # never substitute another number based on word overlap


def test_responses_follow_an_addition_and_stop_when_the_claim_ends(review):
    world, claim, base, targets, source = review
    _, [extra] = world.version(claim, 2, date(2025, 1, 6), {"3": "A separate allegation."},
                               role="supplement", status="active", predecessor=base)
    source.corrected_text = "The defendant denies paragraphs 1 and 3 of Part 1."
    source.save()
    rows = world.find()
    assert {tuple(r["target_paragraph_ids"]) for r in rows} == {(targets[0].id,), (extra.id,)}
    assert response.paragraphs(claim) == [*targets, extra]
    record_procedural_event(world.case, world.user, {"event_kind": "withdrawn", "event_date": "2025-03-01"}, claim.id)
    assert not world.find() and not response.paragraphs(claim)
    assert world.apply({**world.payload, "review_key": rows[0]["review_key"]}).status_code == 400
    assert not ResponseMatch.objects.exists()


def test_claim_review_rechecks_changed_source_and_removed_claim(review):
    world, _, _, _, source = review
    claim = ClaimIssue.objects.create(proceeding=world.case, local_id="A51", title="Delivery amount")
    source.corrected_text = "The defendant refers to A51."
    source.save()
    link, = [s for s in world.find() if s["kind"] == "claim_link"]
    payload = {"paragraph_ids": [source.pk], "claim_local_id": "A51", "review_key": link["review_key"]}
    url = world.url + "/link-claim"
    claim.status = "withdrawn"
    claim.save()
    assert world.api.post(url, payload, format="json").status_code == 400
    assert not ParagraphClaimLink.objects.exists()


def test_no_inactive_or_malformed_selections_reach_the_claim_or_answer_workflows(review):
    world, _, _, targets, _ = review
    for ids in (None, "1", [True], [1.0], [None], [1 << 90], [[1]], [{}]):
        assert world.apply({**world.payload, "source_paragraph_ids": ids}).status_code == 400
        assert world.api.post(world.url + "/link-claim", {"paragraph_ids": ids}, format="json").status_code == 400
    for change in ({"left_out": True}, {"left_out": False, "marks": {"struck": [[0, len(targets[0].text)]]}}):
        ParagraphAnchor.objects.filter(pk=targets[0].id).update(**change)
        assert world.apply(world.payload).status_code == 400
    assert not ResponseMatch.objects.exists()


def test_range_stops_at_the_printed_end_and_does_not_continue_into_new_insertions():
    targets = [ParagraphAnchor(label=n) for n in ("1", "1A", "2", "2A", "3")]
    assert [p.label for p in _resolve_para_ref("1-2", targets)] == ["1", "1A", "2"]
    assert _infer_stance("The letter states “she admits liability” in paragraph 3.") is None
    assert _infer_stance("The defendant partly admits paragraph 2 but denies paragraph 3.") is None
