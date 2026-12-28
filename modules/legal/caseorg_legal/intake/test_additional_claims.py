"""Counterclaim and Third Party Notice drafts through the case intake API."""

from datetime import date
from io import BytesIO

import docx
import pytest
from rest_framework.test import APIClient

from caseorg_core.cases.groups import create_group, set_claim_side, update_group
from caseorg_core.cases.models import ClaimIssue, Party, PartyAddress, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.sync import hooks, rows
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.register import services as register
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion
from caseorg_legal.register.tests import _make_evidence
from caseorg_legal.relief.models import ReliefSought
from caseorg_legal.relief.services import create_relief, set_side

from .apps import ADDITIONAL_CLAIMS_CAPABILITY
from .models import PleadingDraft
from .tests import URL, _text, api, case, user

Role = ProceedingParty.Role


@pytest.fixture
def action(case, user):
    proc, plaintiff, defendant = case
    plaintiff.side = ProceedingParty.Side.OPPOSING
    plaintiff.save(update_fields=["side"])
    defendant.side = ProceedingParty.Side.OURS
    defendant.save(update_fields=["side"])
    parent = register.create_family(proc, user, {"doc_type_code": "nocc", "filed_by": "other"})
    return proc, plaintiff, defendant, parent


def _party(proc, name, role):
    return ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name=name), role=role, side="opposing", status="proposed",
    )


def _claim(proc, local_id, title, by, *, parties=(), groups=()):
    claim = ClaimIssue.objects.create(proceeding=proc, local_id=local_id, title=title, advanced_by=by)
    set_claim_side(claim, "against", party_ids=list(parties), group_ids=list(groups), joinder="joint_several")
    return claim


@pytest.mark.parametrize(
    ("form", "doc_type", "role", "recipient_caption", "response_form"),
    [
        ("counterclaim", "counterclaim", Role.DEFENDANT_BY_COUNTERCLAIM, "Defendant by way of counterclaim", 4),
        ("third_party", "third_party_notice", Role.THIRD_PARTY, "Third party", 6),
    ],
)
def test_build_additional_claim_with_group_claims_and_relief(api, action, form, doc_type, role, recipient_caption, response_form):
    proc, plaintiff, defendant, parent = action
    recipient = _party(proc, "Synthetic Additional Recipient", role)
    recipients = [plaintiff, recipient] if form == "counterclaim" else [recipient]
    group = create_group(proc, name="Additional recipients", member_ids=[party.id for party in recipients])
    _claim(proc, "A1", "Original claim title", plaintiff, parties=[defendant.id])
    _claim(proc, "A2", "Additional claim title", defendant, groups=[group.id])
    create_relief(proc, {"wording": "Additional claim remedy."}, claims=["A2"])
    create_relief(proc, {"wording": "Main action remedy."}, claims=["A1"])
    general = create_relief(proc, {"wording": "Additional costs."})
    set_side(general, "sought_by", party_ids=[defendant.id], group_ids=[], joinder=None)
    set_side(general, "against", party_ids=[], group_ids=[group.id], joinder=None)
    PartyAddress.objects.create(
        proceeding=proc, party=defendant.party, kind=PartyAddress.Kind.SERVICE, line1="10 Synthetic Road",
    )
    request = {
        "form": form,
        "party_ids": [defendant.id],
        "recipient_ids": [party.id for party in recipients],
        "related_family_id": parent.id,
    }
    res = api.post(URL, request, format="json")
    assert res.status_code == 201, res.json()
    body = res.json()
    assert body["register_status"] == "Draft"
    assert body["related_family"]["id"] == parent.id
    assert {row["id"] for row in body["recipients"]} == set(request["recipient_ids"])
    family = DocumentFamily.objects.get(pk=body["family_id"])
    assert (family.doc_type.code, family.branch, family.filed_by, family.related_family_id) == (doc_type, form, "us", parent.id)
    assert family.versions.get().role == DocumentFamilyVersion.Role.PROPOSED
    if form == "counterclaim":
        assert family.party.party_id == defendant.party_id
        assert family.party.role == Role.PLAINTIFF_BY_COUNTERCLAIM
    text = _text(body)
    for expected in (
        recipient.party.name, recipient_caption, f"Filed by: {defendant.party.name}", f"Form {response_form}",
        "Additional claim title", "Additional claim remedy.", "Additional costs.", "jointly and severally",
        "Part 3: Legal Basis", "10 Synthetic Road", "Checklist before filing",
    ):
        assert expected in text
    for unrelated in ("Original claim title", "Main action remedy.", "Place of trial"):
        assert unrelated not in text

    main = api.post(URL, format="json")
    assert main.status_code == 201, main.json()
    assert "Original claim title" in _text(main.json())
    assert "Additional claim title" not in _text(main.json())
    assert "Additional claim remedy." not in _text(main.json())

    duplicate = api.post(URL, request, format="json")
    assert duplicate.status_code == 409 and duplicate.json()["draft_id"] == body["id"]
    draft = PleadingDraft.objects.get(pk=body["id"])
    document = docx.Document(BytesIO(draft.document.head.blob.path.read_bytes()))
    references = [rel.target_ref for rel in document.part.rels.values() if rel.reltype.endswith("/hyperlink")]
    assert references == [f"https://www.bclaws.gov.bc.ca/civix/document/id/lc/statreg/168_2009_04#Form{response_form - 1}"]
    unsupported = set(hooks.capabilities()) - {ADDITIONAL_CLAIMS_CAPABILITY}
    for change in (draft, draft.party_links.get(party=recipient)):
        wire = {"model": change._meta.label, "fields": rows.encode_row(change, rows.UuidCache())}
        assert not hooks.supports_batch([wire], unsupported)
        assert hooks.supports_batch([wire], set(hooks.capabilities()))

    added = _party(proc, "Synthetic Later Recipient", role)
    update_group(group, {"member_ids": request["recipient_ids"] + [added.id]})
    rebuilt = api.post(f"{URL}/{body['id']}/rebuild", format="json")
    assert rebuilt.status_code == 200, rebuilt.json()
    assert "Additional claim title" not in _text(rebuilt.json())
    assert "A2: the claim includes parties outside this draft." in rebuilt.json()["gaps"]


def test_rebuild_and_record_filing_from_the_same_branch(api, user, action):
    proc, plaintiff, defender, _parent = action
    recipient = _party(proc, "Synthetic Third Party", Role.THIRD_PARTY)
    unrelated = _party(proc, "Unrelated Synthetic Third Party", Role.THIRD_PARTY)
    body = api.post(
        URL, {"form": "third_party", "party_ids": [defender.id], "recipient_ids": [recipient.id]}, format="json",
    ).json()
    claim = _claim(proc, "A1", "New fact in second revision", defender, parties=[recipient.id])
    ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="Unassigned general relief.")
    url = f"{URL}/{body['id']}"
    rebuilt = api.post(f"{url}/rebuild", format="json")
    assert rebuilt.status_code == 200 and rebuilt.json()["revision"] == 2
    assert claim.title in _text(rebuilt.json())
    assert "Unassigned general relief." not in _text(rebuilt.json())
    assert {party["id"] for party in body["proposed_parties"]} == {defender.id, recipient.id}
    draft = PleadingDraft.objects.get(pk=body["id"])
    assert claim.title not in draft.document.revisions.get(number=1).text

    _, evidence = _make_evidence(user, proc, "CD-9521", "Synthetic stamped third party notice", area="court_documents")
    filing = {"court_file_number": "S-9521", "filed_on": date.today().isoformat(), "evidence_label": "CD-9521"}
    rejected = api.post(f"{url}/file", {**filing, "named_party_ids": [unrelated.id]}, format="json")
    assert rejected.status_code == 400
    filed = api.post(f"{url}/file", {**filing, "named_party_ids": [recipient.id]}, format="json")
    assert filed.status_code == 200, filed.json()
    assert filed.json()["filed"]["has_copy"]
    draft.refresh_from_db()
    assert draft.filed_version.document_version_id == evidence.id
    assert draft.family.versions.get(role="proposed").status == "superseded"
    recipient.refresh_from_db()
    unrelated.refresh_from_db()
    assert (recipient.status, unrelated.status) == ("named", "proposed")
    assert api.post(f"{url}/rebuild", format="json").status_code == 409


def test_draft_mutations_require_authentication_and_case_membership(api, action):
    proc, plaintiff, defender, _parent = action
    recipient = _party(proc, "Synthetic Third Party", Role.THIRD_PARTY)
    other = Proceeding.objects.create(label="Another case", code="other")
    foreign = _party(other, "Different Case Third Party", Role.THIRD_PARTY)
    values = {"form": "third_party", "party_ids": [defender.id], "recipient_ids": [recipient.id]}
    for changes in (
        {"recipient_ids": [foreign.id]}, {"party_ids": [plaintiff.id]}, {"party_ids": [True]},
        {"recipient_ids": [recipient.id, recipient.id]}, {"related_family_id": 0},
        {"form": "counterclaim"}, {"form": "unknown"},
    ):
        assert api.post(URL, {**values, **changes}, format="json").status_code == 400
    assert not PleadingDraft.objects.exists()
    created = api.post(URL, values, format="json")
    assert created.status_code == 201, created.json()
    draft_id = created.json()["id"]
    for action_name in ("file", "rebuild"):
        assert APIClient().post(f"{URL}/{draft_id}/{action_name}", format="json").status_code in (401, 403)
        foreign_url = f"/api/proceedings/other/pleading-drafts/{draft_id}/{action_name}"
        assert api.post(foreign_url, format="json").status_code == 404


def test_rebuild_only_reads_evidence_still_in_scope(api, user, action):
    proc, _plaintiff, defender, _parent = action
    recipient = _party(proc, "Synthetic Third Party", Role.THIRD_PARTY)
    claim = _claim(proc, "A1", "Evidence for additional claim", defender, parties=[recipient.id])
    evidence, version = _make_evidence(user, proc, "EV-9523", "Synthetic evidence supporting a third party notice")
    acquisition = evidence.acquisitions.get()
    anchor = Anchor.objects.create(version=version, kind="pages", page_start=1, page_end=1, created_by=user)
    EvidenceUse.objects.create(
        proceeding=proc, claim=claim, anchor=anchor, evidence_item=evidence, acquisition=acquisition,
        direction="supports", explanation="Synthetic passage", author=user,
    )
    body = api.post(
        URL, {"form": "third_party", "party_ids": [defender.id], "recipient_ids": [recipient.id]}, format="json",
    ).json()
    assert "Synthetic passage" in _text(body)
    UseGrant.objects.filter(acquisition=acquisition).update(status=UseGrant.Status.REVOKED)
    rebuilt = api.post(f"{URL}/{body['id']}/rebuild", format="json")
    assert rebuilt.status_code == 200, rebuilt.json()
    assert "Synthetic passage" not in _text(rebuilt.json())
    assert "A1: no evidence linked yet." in rebuilt.json()["gaps"]
