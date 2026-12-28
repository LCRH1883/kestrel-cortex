"""Proof and argument maps: reasoning steps, their premises, challenges and cited sources."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor

from .base_models import ReviewStatus, Revisioned
from .proposition_models import FactualProposition, LegalElement


class InferenceStep(Revisioned):
    """An expressly attributed reasoning step from premises to one conclusion.

    The conclusion is exactly one of a proposition, a legal element or an
    allegation (claim). Premises sit in named groups (PremiseGroup). The step is
    the proponent's reasoning, never a court determination: reviewing it records
    that someone checked it, not that it is right. A challenge to a necessary
    premise flags the step (and steps that rely on it) for review at read time;
    nothing is decided automatically.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="inferences")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. I1")
    argument = models.ForeignKey(
        "arguments.Argument", null=True, blank=True, on_delete=models.SET_NULL, related_name="inferences",
        help_text="Argument this step belongs to (same proceeding)",
    )
    conclusion_proposition = models.ForeignKey(
        FactualProposition, null=True, blank=True, on_delete=models.PROTECT, related_name="concluded_by"
    )
    conclusion_element = models.ForeignKey(
        LegalElement, null=True, blank=True, on_delete=models.PROTECT, related_name="concluded_by"
    )
    conclusion_claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.PROTECT, related_name="concluded_by"
    )
    reasoning = models.TextField(help_text="Why the premises lead to the conclusion, in the proponent's terms")
    proponent = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="inferences",
        help_text="Party advancing this reasoning; blank for the analyst's own working step",
    )
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_inference_local_id"),
            models.CheckConstraint(
                condition=(
                    Q(conclusion_proposition__isnull=False, conclusion_element__isnull=True, conclusion_claim__isnull=True)
                    | Q(conclusion_proposition__isnull=True, conclusion_element__isnull=False, conclusion_claim__isnull=True)
                    | Q(conclusion_proposition__isnull=True, conclusion_element__isnull=True, conclusion_claim__isnull=False)
                ),
                name="inference_one_conclusion",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id}"


class PremiseGroup(models.Model):
    """A named set of premises. Groups of one step are all needed (AND).

    joint: every premise in the group is needed together (P1 and P2).
    alternative: any one premise in the group is enough (P1 or P2).
    context: background only; never needed, never makes the step need review.
    A wholly separate line of reasoning to the same conclusion is another
    InferenceStep, not another group.
    """

    class Kind(models.TextChoices):
        JOINT = "joint", "Jointly required"
        ALTERNATIVE = "alternative", "Alternatives (any one)"
        CONTEXT = "context", "Context"

    inference = models.ForeignKey(InferenceStep, on_delete=models.CASCADE, related_name="groups")
    label = models.CharField(max_length=40, help_text="Short name, e.g. A, B")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.JOINT)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["inference", "order", "id"]
        constraints = [models.UniqueConstraint(fields=["inference", "label"], name="uniq_premise_group_label")]


class InferencePremise(models.Model):
    """One premise: a proposition, an evidence use, or another step's conclusion (exactly one)."""

    group = models.ForeignKey(PremiseGroup, on_delete=models.CASCADE, related_name="premises")
    proposition = models.ForeignKey(
        FactualProposition, null=True, blank=True, on_delete=models.PROTECT, related_name="premise_of"
    )
    evidence_use = models.ForeignKey(
        "arguments.EvidenceUse", null=True, blank=True, on_delete=models.PROTECT, related_name="premise_of"
    )
    inference = models.ForeignKey(
        InferenceStep, null=True, blank=True, on_delete=models.PROTECT, related_name="premise_of",
        help_text="Another reasoning step relied on as a premise (a chain)",
    )
    order = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["group", "order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(proposition__isnull=False, evidence_use__isnull=True, inference__isnull=True)
                    | Q(proposition__isnull=True, evidence_use__isnull=False, inference__isnull=True)
                    | Q(proposition__isnull=True, evidence_use__isnull=True, inference__isnull=False)
                ),
                name="premise_one_kind",
            ),
        ]


class InferenceChallenge(Revisioned):
    """A challenge to a reasoning step: to one of its premises, to the step itself, or to its conclusion.

    rebuttal: says the conclusion is wrong; undercutting: says the premises do
    not lead to it; contrary_premise: disputes a premise (target_premise set);
    competing_cause: offers another explanation; credibility: questions a
    source. The challenger is an argument, a proposition, an evidence use or
    another step (at most one), with reasoning in every case.
    """

    class Kind(models.TextChoices):
        CONTRARY_PREMISE = "contrary_premise", "Contrary premise"
        COMPETING_CAUSE = "competing_cause", "Competing cause"
        CREDIBILITY = "credibility", "Credibility concern"
        REBUTTAL = "rebuttal", "Rebuttal (challenges the conclusion)"
        UNDERCUTTING = "undercutting", "Undercutting (challenges the reasoning)"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="inference_challenges")
    target = models.ForeignKey(InferenceStep, on_delete=models.CASCADE, related_name="challenges")
    target_premise = models.ForeignKey(
        InferencePremise, null=True, blank=True, on_delete=models.CASCADE, related_name="challenges",
        help_text="The premise disputed (contrary premise or credibility); blank when the step itself is challenged",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    by_argument = models.ForeignKey(
        "arguments.Argument", null=True, blank=True, on_delete=models.CASCADE, related_name="challenges_made"
    )
    by_proposition = models.ForeignKey(
        FactualProposition, null=True, blank=True, on_delete=models.PROTECT, related_name="challenges_made"
    )
    by_use = models.ForeignKey(
        "arguments.EvidenceUse", null=True, blank=True, on_delete=models.PROTECT, related_name="challenges_made"
    )
    by_inference = models.ForeignKey(
        InferenceStep, null=True, blank=True, on_delete=models.PROTECT, related_name="challenges_made"
    )
    reasoning = models.TextField()
    proponent = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="inference_challenges"
    )
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["target", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(by_argument__isnull=True, by_proposition__isnull=True, by_use__isnull=True)
                    | Q(by_argument__isnull=True, by_proposition__isnull=True, by_inference__isnull=True)
                    | Q(by_argument__isnull=True, by_use__isnull=True, by_inference__isnull=True)
                    | Q(by_proposition__isnull=True, by_use__isnull=True, by_inference__isnull=True)
                ),
                name="challenge_at_most_one_challenger",
            ),
        ]


class ReasoningSource(models.Model):
    """A passage cited for a reasoning step or a challenge (exactly one of each pair)."""

    class Direction(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        QUALIFIES = "qualifies", "Qualifies"

    inference = models.ForeignKey(
        InferenceStep, null=True, blank=True, on_delete=models.CASCADE, related_name="sources"
    )
    challenge = models.ForeignKey(
        InferenceChallenge, null=True, blank=True, on_delete=models.CASCADE, related_name="sources"
    )
    evidence_use = models.ForeignKey(
        "arguments.EvidenceUse", null=True, blank=True, on_delete=models.PROTECT, related_name="reasoning_sources"
    )
    anchor = models.ForeignKey(Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="reasoning_sources")
    direction = models.CharField(max_length=10, choices=Direction.choices, default=Direction.SUPPORTS)
    explanation = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(inference__isnull=False, challenge__isnull=True) | Q(inference__isnull=True, challenge__isnull=False),
                name="reasoning_source_one_owner",
            ),
            models.CheckConstraint(
                condition=Q(evidence_use__isnull=False, anchor__isnull=True) | Q(evidence_use__isnull=True, anchor__isnull=False),
                name="reasoning_source_one_link",
            ),
        ]
