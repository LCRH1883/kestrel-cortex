"""Legal analysis records: the elements of a claim and the factual propositions that bear on them.

These records sit beside, not over,
the existing ones:

- a ClaimIssue (cases) is the allegation or cause of action; a LegalElement is
  one requirement or issue within it, reviewed for this proceeding;
- a FactualProposition is one discrete, attributed assertion about what
  happened. It is work product of one proceeding and keeps its original
  wording separate from the analyst's restatement;
- PropositionPosition is what a party says about that proposition, citing the
  paragraph or passage where they say it (cases.Position does the same for a
  whole claim);
- ElementProposition says how a proposition bears on a claim (and, optionally,
  one element of it). One proposition may bear on several claims.

Evidence for a proposition is an arguments.EvidenceUse whose ``proposition`` is
set: the same grant-checked record used for claims, never a second copy.

Review state, dispute state and party position are separate axes; none of them
changes another, and none of them is a court finding.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, Position, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor


class ReviewStatus(models.TextChoices):
    PROPOSED = "proposed", "Proposed"
    REVIEWED = "reviewed", "Reviewed"
    REJECTED = "rejected", "Rejected"


class Revisioned(models.Model):
    """Optimistic concurrency: every update must name the revision it was based on."""

    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class LegalElement(Revisioned):
    """One legal requirement or issue within a claim, as reviewed for this proceeding.

    Not shipped as universal law: ``template_source`` records where a checklist
    came from (blank for the user's own), and ``review_status`` whether anyone
    has checked it against current law for this proceeding and stage.
    """

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="elements")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="children",
        help_text="Nested sub-element; must belong to the same claim",
    )
    label = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)
    jurisdiction = models.CharField(max_length=60, blank=True, default="BC")
    stage = models.CharField(max_length=120, blank=True, help_text="Procedural stage this was reviewed for")
    burden_party = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Party bearing the burden, once reviewed",
    )
    template_source = models.CharField(max_length=300, blank=True)
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["claim", "order", "id"]
        constraints = [models.CheckConstraint(condition=~Q(parent=models.F("id")), name="element_not_own_parent")]

    def __str__(self) -> str:
        return f"{self.claim} · {self.label}"


class FactualProposition(Revisioned):
    class DisputeState(models.TextChoices):
        UNKNOWN = "unknown", "Not yet known"
        UNDISPUTED = "undisputed", "Not disputed"
        DISPUTED = "disputed", "Disputed"
        ADMITTED = "admitted", "Admitted"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="propositions")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. P3")
    text = models.TextField(help_text="The proposition as the analyst states it")
    original_text = models.TextField(blank=True, help_text="Original wording, e.g. as pleaded; never rewritten")
    advanced_by = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.PROTECT, related_name="propositions",
        help_text="Party asserting it; blank for a neutral working proposition",
    )
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="propositions",
        help_text="Filed paragraph the original wording comes from",
    )
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.SET_NULL, related_name="propositions"
    )
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    dispute_state = models.CharField(max_length=10, choices=DisputeState.choices, default=DisputeState.UNKNOWN)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_proposition_local_id"),
        ]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.text[:60]}"


class PropositionPosition(models.Model):
    """One party's response to a proposition, citing where they make it."""

    proposition = models.ForeignKey(FactualProposition, on_delete=models.CASCADE, related_name="positions")
    party = models.ForeignKey(ProceedingParty, on_delete=models.PROTECT, related_name="proposition_positions")
    stance = models.CharField(max_length=15, choices=Position.Stance.choices)
    summary = models.TextField(blank=True)
    paragraph = models.ForeignKey(
        PleadingParagraph, null=True, blank=True, on_delete=models.PROTECT, related_name="proposition_positions"
    )
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="proposition_positions",
        help_text="Passage where the position is taken, if not a pleading",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proposition", "id"]
        constraints = [
            # Amendments add a row citing the new paragraph; earlier rows stay reproducible.
            models.UniqueConstraint(
                fields=["proposition", "party", "paragraph"], condition=Q(paragraph__isnull=False),
                name="uniq_prop_position_paragraph",
            ),
        ]


class ElementProposition(models.Model):
    """How a proposition bears on a claim, and optionally on one element of it."""

    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        NECESSARY = "necessary", "Necessary"
        BACKGROUND = "background", "Background"

    claim = models.ForeignKey(ClaimIssue, on_delete=models.CASCADE, related_name="proposition_links")
    element = models.ForeignKey(
        LegalElement, null=True, blank=True, on_delete=models.CASCADE, related_name="proposition_links"
    )
    proposition = models.ForeignKey(FactualProposition, on_delete=models.CASCADE, related_name="links")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.SUPPORTS)
    reasoning = models.TextField(blank=True)
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["claim", "element", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["element", "proposition"], condition=Q(element__isnull=False), name="uniq_element_proposition"
            ),
            models.UniqueConstraint(
                fields=["claim", "proposition"], condition=Q(element__isnull=True), name="uniq_claim_proposition"
            ),
        ]


class Incident(Revisioned):
    """A named group of events, as one proceeding's work product. Not an assumed wrong.

    Events are linked, never copied: one event may sit in several incidents,
    in different roles, and in incidents of different proceedings.
    """

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="incidents")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. INC-1")
    label = models.CharField(max_length=300)
    summary = models.TextField(blank=True, help_text="Neutral summary")
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children",
        help_text="Larger incident this one is part of (same proceeding)",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_incident_local_id")]

    def __str__(self) -> str:
        return f"{self.proceeding.code}-{self.local_id} {self.label}"


class IncidentEvent(models.Model):
    class Role(models.TextChoices):
        CORE = "core", "Core"
        CONTRIBUTING = "contributing", "Contributing condition"
        AFTERMATH = "aftermath", "Aftermath"
        COMPETING = "competing", "Competing account"
        CONTEXT = "context", "Context"

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name="memberships")
    event = models.ForeignKey("chronology.Event", on_delete=models.CASCADE, related_name="incident_memberships")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.CORE)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["incident", "id"]
        constraints = [models.UniqueConstraint(fields=["incident", "event"], name="uniq_incident_event")]


class GraphView(Revisioned):
    """A saved, private relationship-map view: what to show and how it was laid out.

    Stores a request (roots, cases, filters), never data or permission: opening
    it re-runs the projection under the scope in force at that moment.
    """

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="graph_views")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="graph_views")
    name = models.CharField(max_length=200)
    class Kind(models.TextChoices):
        RELATIONSHIP = "relationship", "Relationship map"
        PROOF = "proof", "Proof map"

    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.RELATIONSHIP)
    config = models.JSONField(default=dict, help_text="roots, compare, mode, depth, filters")

    class Meta:
        ordering = ["proceeding", "name", "id"]


class GraphLayoutPosition(models.Model):
    """Where the user put one node in a saved view. Presentation only."""

    view = models.ForeignKey(GraphView, on_delete=models.CASCADE, related_name="positions")
    node_id = models.CharField(max_length=80)
    x = models.FloatField()
    y = models.FloatField()
    pinned = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["view", "node_id"], name="uniq_view_node")]


# ------------------------------------------------------------------ proof and argument maps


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


# ------------------------------------------------------------------ key events, source origins


class KeyEventReview(Revisioned):
    """A user's reviewed materiality priority for one event or incident in one proceeding.

    Stored apart from the structural indicators and never derived from them: a low-degree event may be the most
    material one. "Not material" and "Deferred" record a dismissal or deferral of a key-event candidate, with the
    explanation as the rationale. Never a finding.
    """

    class Priority(models.TextChoices):
        HIGH = "high", "High priority"
        MEDIUM = "medium", "Medium priority"
        LOW = "low", "Low priority"
        DEFERRED = "deferred", "Deferred"
        NOT_MATERIAL = "not_material", "Not material"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="key_event_reviews")
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="key_event_reviews"
    )
    incident = models.ForeignKey(
        Incident, null=True, blank=True, on_delete=models.CASCADE, related_name="key_event_reviews"
    )
    priority = models.CharField(max_length=12, choices=Priority.choices)
    explanation = models.TextField(blank=True, help_text="Why; for a dismissal or deferral, the rationale")
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="key_event_reviews"
    )
    elements = models.ManyToManyField(LegalElement, blank=True, related_name="key_event_reviews")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=False, incident__isnull=True) | Q(event__isnull=True, incident__isnull=False),
                name="key_event_review_one_target",
            ),
            models.UniqueConstraint(
                fields=["proceeding", "event"], condition=Q(event__isnull=False), name="uniq_key_event_review_event"
            ),
            models.UniqueConstraint(
                fields=["proceeding", "incident"], condition=Q(incident__isnull=False),
                name="uniq_key_event_review_incident",
            ),
        ]


class SourceOriginGroup(Revisioned):
    """Evidence items this proceeding has reviewed as sharing one origin (a copy, a forward, a quoted chain).

    A review aid for counting independent sources. Grouping never merges, hides or deduplicates
    anything: every item, occurrence, acquisition, grant and case-specific use stays as it is. "Proposed" groups
    are not counted as one origin; "independent" records a review that the items do NOT share an origin.
    Identical bytes (one Blob) are one origin without any group.
    """

    class ReviewStatus(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        REVIEWED = "reviewed", "Reviewed: one origin"
        INDEPENDENT = "independent", "Reviewed: independent"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="source_origin_groups")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. SO1")
    label = models.CharField(max_length=300)
    basis = models.TextField(blank=True, help_text="Why these items share (or do not share) an origin")
    review_status = models.CharField(max_length=12, choices=ReviewStatus.choices, default=ReviewStatus.PROPOSED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_source_origin_local_id")
        ]


class SourceOriginMember(models.Model):
    group = models.ForeignKey(SourceOriginGroup, on_delete=models.CASCADE, related_name="members")
    evidence_item = models.ForeignKey(
        "documents.EvidenceItem", on_delete=models.PROTECT, related_name="origin_memberships"
    )
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["group", "id"]
        constraints = [
            models.UniqueConstraint(fields=["group", "evidence_item"], name="uniq_source_origin_member")
        ]


# ------------------------------------------------------------------ suggestions and search terms


class GraphSuggestion(Revisioned):
    """A candidate record proposed by an AI provider, a deterministic rule or an import.

    Stored independently of any model stream. It never becomes a record by itself: a user accepts it, and the
    normal service then creates the record with its usual defaults (so an accepted relation is still "proposed"
    until reviewed, and nothing is a court finding). Citations are resolved on the server; a citation that does not
    resolve, or that the requested destination may not see, leaves the suggestion unresolved, never verified.
    """

    class Kind(models.TextChoices):
        EVENT = "event", "Event"
        DATE_ASSERTION = "date_assertion", "Date assertion"
        EVENT_RELATION = "event_relation", "Event relationship"
        PROPOSITION = "proposition", "Factual proposition"
        INCIDENT_LINK = "incident_link", "Incident membership"
        INFERENCE = "inference", "Reasoning step"
        COMMON_ORIGIN = "common_origin", "Common origin"
        INCONSISTENCY = "inconsistency", "Possible inconsistency"
        KEY_EVENT = "key_event", "Key-event candidate"
        SEARCH_TERM = "search_term", "Search term"

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        NEEDS_SOURCES = "needs_sources", "More sources requested"
        UNRESOLVED = "unresolved", "Left unresolved"

    class Origin(models.TextChoices):
        AI = "ai", "AI provider"
        RULE = "rule", "Deterministic rule"
        IMPORT = "import", "Import"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="graph_suggestions")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. SG1")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    payload = models.JSONField(default=dict, help_text="Normalised candidate (server-validated; opaque ids resolved)")
    rationale = models.TextField(blank=True)
    unresolved_questions = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PROPOSED)
    citations_ok = models.BooleanField(default=False, help_text="Every citation resolved and permitted")
    problems = models.JSONField(default=list, blank=True, help_text="[{code, message}] from server validation")
    origin = models.CharField(max_length=8, choices=Origin.choices, default=Origin.AI)
    rule = models.CharField(max_length=60, blank=True, help_text="Deterministic rule name, for origin=rule")
    provider_name = models.CharField(max_length=120, blank=True)
    model_id = models.CharField(max_length=200, blank=True)
    run_id = models.CharField(max_length=160, blank=True)
    destination = models.CharField(max_length=15, blank=True, help_text="Policy destination the proposer worked under")
    idempotency_key = models.CharField(max_length=160, blank=True)
    edited = models.BooleanField(default=False, help_text="Changed by the user before acceptance")
    accepted_kind = models.CharField(max_length=20, blank=True)
    accepted_id = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_graph_suggestion_local_id"),
            models.UniqueConstraint(
                fields=["proceeding", "idempotency_key"], condition=~Q(idempotency_key=""),
                name="uniq_graph_suggestion_idempotency",
            ),
        ]
        indexes = [models.Index(fields=["proceeding", "status"])]


class SuggestionCitation(models.Model):
    class Role(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        CHALLENGES = "challenges", "Challenges"
        DESCRIBES = "describes", "Describes"
        CONTEXT = "context", "Context"

    suggestion = models.ForeignKey(GraphSuggestion, on_delete=models.CASCADE, related_name="citations")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="suggestion_citations",
        help_text="Null when the cited reference did not resolve",
    )
    reference = models.CharField(max_length=120, help_text="The reference as proposed, e.g. anchor:52")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.SUPPORTS)
    quote = models.TextField(blank=True, help_text="Server-resolved passage text (never the proposer's wording)")
    resolved = models.BooleanField(default=False)
    problem = models.CharField(max_length=300, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["suggestion", "order", "id"]


class SuggestionReview(models.Model):
    """Append-only review history of a suggestion."""

    suggestion = models.ForeignKey(GraphSuggestion, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_status = models.CharField(max_length=14)
    to_status = models.CharField(max_length=14)
    note = models.TextField(blank=True)
    changes = models.JSONField(default=dict, blank=True, help_text="Fields the reviewer edited: {field: [old, new]}")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["suggestion", "created_at", "id"]


class SearchTerm(models.Model):
    """A reviewed alias, synonym or tag that makes a record easier to find in ordinary search.

    Primary data, kept apart from the record's own text and from any source quote; searchable with AI turned off.
    A term is returned only while its target is visible to the proceeding.
    """

    class Kind(models.TextChoices):
        ALIAS = "alias", "Alias"
        SYNONYM = "synonym", "Synonym"
        TAG = "tag", "Topic tag"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="search_terms")
    term = models.CharField(max_length=200)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.ALIAS)
    target_kind = models.CharField(max_length=12, help_text="event|prop|incident|claim|element|item|inference")
    target_id = models.PositiveIntegerField()
    note = models.CharField(max_length=300, blank=True)
    suggestion = models.ForeignKey(
        GraphSuggestion, null=True, blank=True, on_delete=models.SET_NULL, related_name="search_terms"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["proceeding", "term", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["proceeding", "term", "target_kind", "target_id"], name="uniq_search_term_target"
            )
        ]


class SuggestionRun(models.Model):
    """One request for AI suggestions, run in the worker. Its suggestions are stored as they arrive, so an
    interrupted run keeps what it already proposed."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="suggestion_runs")
    run_id = models.CharField(max_length=160, unique=True)
    profile = models.ForeignKey("ai.AiProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    destination = models.CharField(max_length=15, blank=True)
    scope = models.JSONField(default=dict, help_text='{"kind": "claim"|"incident"|"event", "id": ...}')
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    error = models.TextField(blank=True)
    created_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


# ------------------------------------------------------------------ frozen exports


class GraphSnapshot(models.Model):
    """A frozen, audience-cleared export of one analysis view.

    ``data`` is the permitted projection as it stood when frozen (rows, nodes, edges, source register with
    paper locations in the chosen binder edition, input revisions); the files rendered from it are stored in
    ``GraphSnapshotFile`` with their hashes. Once ready, nothing here changes: a later edit or reprint never
    remaps a frozen page. Shareable snapshots contain only material cleared for that audience.
    """

    class Kind(models.TextChoices):
        CHRONOLOGY = "chronology", "Chronology table"
        MATRIX = "matrix", "Claim-element matrix"
        RELATIONSHIP = "relationship", "Incident relationship diagrams"
        PROOF = "proof", "Proof chart"
        KEY_EVENTS = "key_events", "Key-event checklist (private)"
        WORKSHEET = "worksheet", "Argument worksheet (private)"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        BUILDING = "building", "Building"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="graph_snapshots")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. EX1")
    title = models.CharField(max_length=300)
    kind = models.CharField(max_length=14, choices=Kind.choices)
    audience = models.CharField(max_length=10, choices=[("private", "Private work product"), ("shareable", "Shareable with the court and parties")])
    request = models.JSONField(default=dict, help_text="What the user selected: scope, view, filters, date range, formats")
    binder_edition = models.ForeignKey(
        "binders.BinderEdition", null=True, blank=True, on_delete=models.PROTECT, related_name="graph_snapshots",
        help_text="Frozen edition whose paper locations the export resolves",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error = models.TextField(blank=True)
    data = models.JSONField(null=True, blank=True, help_text="Frozen permitted projection (see the frozen-export contract)")
    data_sha256 = models.CharField(max_length=64, blank=True)
    manifest = models.JSONField(null=True, blank=True, help_text="Files with sha256 and size")
    manifest_sha256 = models.CharField(max_length=64, blank=True)
    omitted_count = models.PositiveIntegerField(
        default=0, help_text="Records left out for the audience; shown in the app only, never in the files"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    frozen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["proceeding", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_graph_snapshot_local_id"),
        ]


class GraphSnapshotFile(models.Model):
    """One rendered file of a frozen snapshot (PDF, SVG, HTML, JSON or the ZIP pack). Never rewritten."""

    snapshot = models.ForeignKey(GraphSnapshot, on_delete=models.CASCADE, related_name="files")
    name = models.CharField(max_length=200, help_text="File name inside the pack, e.g. chronology.pdf")
    media_type = models.CharField(max_length=80)
    content = models.BinaryField()
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["snapshot", "name"]
        constraints = [models.UniqueConstraint(fields=["snapshot", "name"], name="uniq_graph_snapshot_file")]


# ------------------------------------------------------------------ patterns and storylines


class PatternHypothesis(Revisioned):
    """A proposed pattern across incidents or events, with reviewed inclusion criteria.

    Not a confirmed finding: a cluster, co-occurrence or recurrent party never becomes "coordinated conduct". Each
    member says whether it is a candidate instance, a reviewed instance, a counterexample or context, and why.
    """

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        UNDER_REVIEW = "under_review", "Under review"
        REVIEWED = "reviewed", "Reviewed"
        SET_ASIDE = "set_aside", "Set aside"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="pattern_hypotheses")
    local_id = models.CharField(max_length=20, help_text="Stable ID within the proceeding, e.g. PAT-1")
    label = models.CharField(max_length=300)
    proposition = models.TextField(help_text="What the pattern would be, stated neutrally")
    criteria = models.TextField(blank=True, help_text="Inclusion criteria an instance must meet")
    rationale = models.TextField(blank=True)
    proponent = models.ForeignKey(
        ProceedingParty, null=True, blank=True, on_delete=models.SET_NULL, related_name="pattern_hypotheses"
    )
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PROPOSED)
    claim = models.ForeignKey(
        ClaimIssue, null=True, blank=True, on_delete=models.SET_NULL, related_name="pattern_hypotheses"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["proceeding", "id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "local_id"], name="uniq_pattern_local_id")
        ]


class PatternMember(models.Model):
    class Relation(models.TextChoices):
        CANDIDATE = "candidate", "Candidate instance"
        REVIEWED = "reviewed", "Reviewed instance"
        COUNTEREXAMPLE = "counterexample", "Counterexample"
        CONTEXT = "context", "Context"

    pattern = models.ForeignKey(PatternHypothesis, on_delete=models.CASCADE, related_name="members")
    event = models.ForeignKey(
        "chronology.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="pattern_memberships"
    )
    incident = models.ForeignKey(
        Incident, null=True, blank=True, on_delete=models.CASCADE, related_name="pattern_memberships"
    )
    relation = models.CharField(max_length=15, choices=Relation.choices, default=Relation.CANDIDATE)
    explanation = models.TextField(blank=True, help_text="Why it fits, or does not fit, the criteria")
    anchor = models.ForeignKey(
        Anchor, null=True, blank=True, on_delete=models.PROTECT, related_name="pattern_members",
        help_text="Cited passage for the explanation, if any",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pattern", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=False, incident__isnull=True) | Q(event__isnull=True, incident__isnull=False),
                name="pattern_member_one_target",
            ),
            models.UniqueConstraint(
                fields=["pattern", "event"], condition=Q(event__isnull=False), name="uniq_pattern_member_event"
            ),
            models.UniqueConstraint(
                fields=["pattern", "incident"], condition=Q(incident__isnull=False), name="uniq_pattern_member_incident"
            ),
        ]

from .document_models import DocumentJob, DocumentJobItem, DocumentRow, TransactionDecision  # noqa: E402,F401
from .reconciliation_models import PaymentAllocation, ReviewedInvoice  # noqa: E402,F401
from .mention_models import MentionDecision, MentionRow  # noqa: E402,F401
