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

# Every model of this app is imported here, so Django finds it and it can be imported from here.
# The order is the order the models register in; court_models imports from this file, so it comes after
# the records it uses.
from .base_models import ReviewStatus, Revisioned  # noqa: F401
from .proposition_models import LegalElement, FactualProposition, PropositionPosition, ElementProposition  # noqa: F401
from .incident_models import Incident, IncidentEvent  # noqa: F401
from .graph_view_models import GraphView, GraphLayoutPosition  # noqa: F401
from .inference_models import (  # noqa: F401
    InferenceStep,
    PremiseGroup,
    InferencePremise,
    InferenceChallenge,
    ReasoningSource,
)
from .key_event_models import KeyEventReview  # noqa: F401
from .source_origin_models import SourceOriginGroup, SourceOriginMember  # noqa: F401
from .suggestion_models import (  # noqa: F401
    GraphSuggestion,
    SuggestionCitation,
    SuggestionReview,
    SearchTerm,
    SuggestionRun,
)
from .snapshot_models import GraphSnapshot, GraphSnapshotFile  # noqa: F401
from .pattern_models import PatternHypothesis, PatternMember  # noqa: F401
from .document_models import DocumentJob, DocumentJobItem, DocumentRow, TransactionDecision  # noqa: F401
from .reconciliation_models import PaymentAllocation, ReviewedInvoice  # noqa: F401
from .mention_models import MentionDecision, MentionRow  # noqa: F401
from .link_basis_models import LinkBasis  # noqa: F401
from .court_models import ReliefBasis, RulingLink  # noqa: F401
from .link_models import LinkAutomation, LinkWorkItem  # noqa: F401
from .origin_models import OriginCheck, OriginMatch, OriginPrint  # noqa: F401
from .template_models import ClaimTemplate, ClaimTemplateElement  # noqa: F401
from .statement_models import StatementComparison, StatementPairAnswer  # noqa: F401
