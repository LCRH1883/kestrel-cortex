"""Search for reasoning steps: own proceeding only, and never a step whose sources are hidden (also through chains)."""

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.documents.models import UseGrant

from .models import InferencePremise, InferenceStep, PremiseGroup
from .services.inference_search import search_provider, visible_step_ids


def _step(world, local_id, reasoning, *, use=None, chain=None):
    claim = ClaimIssue.objects.get(proceeding=world["C1"], local_id="A12")
    step = InferenceStep.objects.create(proceeding=world["C1"], local_id=local_id, conclusion_claim=claim,
                                        reasoning=reasoning, created_by=world["user"])
    group = PremiseGroup.objects.create(inference=step, label="A")
    InferencePremise.objects.create(group=group, evidence_use=use, inference=chain)
    return step


def _search(world, code, text):
    return search_provider(user=world["user"], proceeding=world[code], query=text, normalized=text, limit=10)


def test_inference_search_respects_scope_and_derived_restrictions(world):
    use = EvidenceUse.objects.filter(proceeding=world["C1"]).select_related("evidence_item").first()
    base = _step(world, "I90", "membrane approval sequence", use=use)
    chained = _step(world, "I91", "membrane approval consequence", chain=base)
    assert {base.id, chained.id} <= visible_step_ids(world["C1"])
    hits = _search(world, "C1", "membrane approval")
    assert {h["title"].split(" ")[0] for h in hits} >= {"I90", "I91"}
    assert hits[0]["url"].startswith("/c/C1/analysis/proof?claim=A12&inference=")
    # Another proceeding never sees this proceeding's reasoning.
    assert _search(world, "C2", "membrane approval") == []
    # Revoking the grant behind the evidence use hides the step and the step relying on it.
    UseGrant.objects.filter(acquisition__evidence_item=use.evidence_item, proceeding=world["C1"]).update(
        status=UseGrant.Status.REVOKED)
    assert not ({base.id, chained.id} & visible_step_ids(world["C1"]))
    assert not [h for h in _search(world, "C1", "membrane approval") if h["title"].startswith(("I90", "I91"))]
