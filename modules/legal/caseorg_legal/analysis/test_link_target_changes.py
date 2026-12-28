"""Changes to operative targets trigger scoped, deduplicated background work."""

from django.contrib.auth import get_user_model

from caseorg_core.cases.groups import update_group
from caseorg_core.cases.models import (
    ClaimIssue,
    ClaimParty,
    Party,
    PartyGroup,
    PartyIdentifier,
    Position,
    Proceeding,
    ProceedingParty,
)
from caseorg_core.cases.parties import role_group, set_claim_selection
from caseorg_core.extraction.tests import user  # noqa: F401

from .link_models import LinkWorkItem
from .models import ElementProposition, FactualProposition
from .services import link_jobs
from .services.link_targets import read_claim_targets
from .test_evidence_matching import receipt_case  # noqa: F401


def _claim_and_party(case):
    return (
        ClaimIssue.objects.get(proceeding=case, local_id="A1709"),
        ProceedingParty.objects.get(proceeding=case, party__name="Orchard Supplier"),
    )


def test_verified_identifier_approval_and_removal_rescan_only_covered_targets(
    user, receipt_case, django_capture_on_commit_callbacks,
):
    claim, party = _claim_and_party(receipt_case)
    set_claim_selection(claim, ClaimParty.Relation.AGAINST, party_ids=[party.pk], group_ids=[])
    other = Proceeding.objects.get(code="C2")
    foreign_role = ProceedingParty.objects.create(
        proceeding=other, party=party.party, role="defendant", side="opposing",
    )
    foreign_claim = ClaimIssue.objects.create(proceeding=other, local_id="A1709", title="Another proceeding")
    set_claim_selection(foreign_claim, ClaimParty.Relation.AGAINST, party_ids=[foreign_role.pk], group_ids=[])
    fact = FactualProposition.objects.create(proceeding=other, local_id="P1709", text="R-1709", created_by=user)
    ElementProposition.objects.create(claim=foreign_claim, proposition=fact, created_by=user)
    actor_without_consent = get_user_model().objects.create_user(username="matcher-no-identifier-consent")
    link_jobs.set_enabled(receipt_case, actor_without_consent, False)
    link_jobs.set_enabled(receipt_case, user, True)
    with django_capture_on_commit_callbacks(execute=True):
        alias = PartyIdentifier.objects.create(party=party.party, kind="alias", value="Synthetic Orchard", verified=False)
        PartyIdentifier.objects.create(
            party=party.party, kind="email", value="private@example.test", is_contact=True, verified=True,
        )
    assert not LinkWorkItem.objects.exists()

    with django_capture_on_commit_callbacks(execute=True):
        alias.verified = True
        alias.save(update_fields=["verified"])
        alias.save(update_fields=["verified"])
    assert LinkWorkItem.objects.count() == 2
    assert set(LinkWorkItem.objects.values_list("automation__proceeding_id", "automation__actor_id")) == {
        (receipt_case.pk, user.pk),
    }
    current = LinkWorkItem.objects.get(target__proposition__local_id="P1709")
    target = read_claim_targets(receipt_case, claim_local_id="A1709", proposition_local_id="P1709")
    assert current.target_digest == target["digest"]
    assert target["parties"][0]["identifiers"] == [{"kind": "alias", "value": "Synthetic Orchard"}]

    with django_capture_on_commit_callbacks(execute=True):
        alias.delete()
    assert LinkWorkItem.objects.count() == 4
    assert not read_claim_targets(receipt_case, claim_local_id="A1709")["parties"][0]["identifiers"]


def test_bulk_claim_and_group_edits_and_role_removal_trigger_current_targets(
    user, receipt_case, django_capture_on_commit_callbacks,
):
    claim, party = _claim_and_party(receipt_case)
    group = PartyGroup.objects.create(proceeding=receipt_case, name="Synthetic Respondents")
    dependent = role_group(receipt_case, ProceedingParty.Role.DEFENDANT)
    link_jobs.set_enabled(receipt_case, user, True)
    with django_capture_on_commit_callbacks(execute=True):
        set_claim_selection(claim, ClaimParty.Relation.AGAINST, party_ids=[], group_ids=[group.pk, dependent.pk])
    assert LinkWorkItem.objects.count() == 2
    with django_capture_on_commit_callbacks(execute=True):
        party.role = ProceedingParty.Role.THIRD_PARTY
        party.save(update_fields=["role"])
    assert LinkWorkItem.objects.count() == 4
    with django_capture_on_commit_callbacks(execute=True):
        update_group(group, {"member_ids": [party.pk]})
    assert LinkWorkItem.objects.count() == 6
    with django_capture_on_commit_callbacks(execute=True):
        update_group(group, {"member_ids": [party.pk]})
    assert LinkWorkItem.objects.count() == 6

    another = ProceedingParty.objects.create(
        proceeding=receipt_case, party=Party.objects.create(name="Synthetic Third Party", kind="organization"),
        role="respondent", side="opposing",
    )
    with django_capture_on_commit_callbacks(execute=True):
        set_claim_selection(claim, ClaimParty.Relation.AGAINST, party_ids=[another.pk], group_ids=[])
    assert LinkWorkItem.objects.count() == 8


def test_paragraph_and_position_edits_and_direct_deletion_rescan_but_claim_erasure_does_not(
    user, receipt_case, django_capture_on_commit_callbacks,
):
    claim, _ = _claim_and_party(receipt_case)
    paragraph = claim.paragraph_links.get(paragraph__version__doc_type="nocc").paragraph
    position = Position.objects.get(claim=claim)
    link_jobs.set_enabled(receipt_case, user, True)
    with django_capture_on_commit_callbacks(execute=True):
        paragraph.text = paragraph.text.replace("noon", "11:00")
        paragraph.save(update_fields=["text"])
    assert LinkWorkItem.objects.count() == 2
    position.summary = "Receipt disputed pending source verification."
    position.save(update_fields=["summary"])
    assert LinkWorkItem.objects.count() == 4
    with django_capture_on_commit_callbacks(execute=True):
        position.delete()
    assert LinkWorkItem.objects.count() == 6
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        claim.delete()
    assert not callbacks
    assert not LinkWorkItem.objects.exists()


def test_register_response_paragraph_correction_and_removal_refresh_affected_targets(
    user, receipt_case, django_capture_on_commit_callbacks,
):
    from caseorg_legal.register.models import DocumentFamilyVersion, ParagraphClaimLink, ResponseMatch

    from .test_link_targets import _family, _paragraph

    claim, respondent = _claim_and_party(receipt_case)
    version = DocumentFamilyVersion.objects.create(
        family=_family(receipt_case, user, "Synthetic statement"), version_number=1, created_by=user,
    )
    pleaded = _paragraph(version, user, "8", "The supplier received R-1709.")
    answered = _paragraph(version, user, "9", "Receipt is disputed.", order=2)
    ParagraphClaimLink.objects.create(claim=claim, paragraph=pleaded, created_by=user)
    ResponseMatch.objects.create(
        target_claim=claim, source_paragraph=pleaded, responding_paragraph=answered,
        responding_party=respondent, stance="denies", reviewed_by=user,
    )
    link_jobs.set_enabled(receipt_case, user, True)
    answered.corrected_text = "Receipt by noon is disputed."
    answered.save(update_fields=["corrected_text"])
    assert LinkWorkItem.objects.count() == 2
    with django_capture_on_commit_callbacks(execute=True):
        answered.delete()
    assert LinkWorkItem.objects.count() == 4
    assert ResponseMatch.objects.get(source_paragraph=pleaded).responding_paragraph_id is None


def test_direct_party_removal_captures_surviving_group_targets_before_membership_cascades(
    user, receipt_case, django_capture_on_commit_callbacks,
):
    claim, _ = _claim_and_party(receipt_case)
    member = ProceedingParty.objects.create(
        proceeding=receipt_case, party=Party.objects.create(name="Synthetic Group Member", kind="organization"),
        role="respondent", side="opposing",
    )
    group = PartyGroup.objects.create(proceeding=receipt_case, name="Synthetic Group")
    update_group(group, {"member_ids": [member.pk]})
    set_claim_selection(claim, ClaimParty.Relation.AGAINST, party_ids=[], group_ids=[group.pk])
    link_jobs.set_enabled(receipt_case, user, True)
    with django_capture_on_commit_callbacks(execute=True):
        member.delete()
    assert LinkWorkItem.objects.count() == 2
    assert not group.members.exists()
