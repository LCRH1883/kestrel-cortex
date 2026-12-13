"""API routes for the analysis app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>"

urlpatterns = [
    path(f"{P}/analysis/issue-matrix", api.matrix),
    path(f"{P}/claims/<str:local_id>/elements", api.claim_elements),
    path(f"{P}/analysis/elements/<int:element_id>", api.element_detail),
    path(f"{P}/analysis/propositions", api.propositions),
    path(f"{P}/analysis/propositions/<str:local_id>", api.proposition_detail),
    path(f"{P}/analysis/propositions/<str:local_id>/positions", api.proposition_positions),
    path(f"{P}/analysis/propositions/<str:local_id>/links", api.proposition_links),
    path(f"{P}/analysis/proposition-positions/<int:position_id>", api.position_detail),
    path(f"{P}/analysis/proposition-links/<int:link_id>", api.link_detail),
]

# Relationship map (see api_graph) and its writes (api_writes).
from . import api_graph, api_writes  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/graph", api_graph.graph),
    path(f"{P}/analysis/paths", api_graph.paths),
    path(f"{P}/analysis/event-relations", api_writes.relations),
    path(f"{P}/analysis/event-relations/<int:relation_id>", api_writes.relation_detail),
    path(f"{P}/analysis/event-relations/<int:relation_id>/sources", api_writes.relation_sources),
    path(f"{P}/analysis/event-relations/<int:relation_id>/sources/<int:source_id>", api_writes.relation_source_detail),
    path(f"{P}/analysis/incidents", api_writes.incidents),
    path(f"{P}/analysis/incidents/<str:local_id>", api_writes.incident_detail),
    path(f"{P}/analysis/incidents/<str:local_id>/events", api_writes.incident_events),
    path(f"{P}/analysis/incidents/<str:local_id>/events/<int:membership_id>", api_writes.incident_event_detail),
    path(f"{P}/analysis/graph-views", api_writes.graph_views),
    path(f"{P}/analysis/graph-views/<int:view_id>", api_writes.graph_view_detail),
    path(f"{P}/analysis/graph-views/<int:view_id>/positions", api_writes.graph_view_positions),
]

# Timeline lenses (api_timeline) and incident context finders.
from . import api_timeline  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/timeline", api_timeline.timeline),
    path(f"{P}/analysis/incidents/<str:local_id>/find", api_timeline.incident_find),
]

# Proof and argument maps (api_proof).
from . import api_proof  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/proof", api_proof.proof),
    path(f"{P}/analysis/inferences", api_proof.inferences),
    path(f"{P}/analysis/inferences/<str:local_id>", api_proof.inference_detail),
    path(f"{P}/analysis/inferences/<str:local_id>/groups", api_proof.inference_groups),
    path(f"{P}/analysis/premise-groups/<int:group_id>", api_proof.group_detail),
    path(f"{P}/analysis/premise-groups/<int:group_id>/premises", api_proof.group_premises),
    path(f"{P}/analysis/premises/<int:premise_id>", api_proof.premise_detail),
    path(f"{P}/analysis/inferences/<str:local_id>/sources", api_proof.inference_sources),
    path(f"{P}/analysis/reasoning-sources/<int:source_id>", api_proof.source_detail),
    path(f"{P}/analysis/challenges", api_proof.challenges),
    path(f"{P}/analysis/challenges/<int:challenge_id>", api_proof.challenge_detail),
    path(f"{P}/analysis/challenges/<int:challenge_id>/sources", api_proof.challenge_sources),
]

# Key events, source origins, review impact, gaps and the overview dashboard.
from . import api_gaps, api_key_events, api_origins  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/key-events", api_key_events.key_events),
    path(f"{P}/analysis/key-events/<int:event_id>", api_key_events.key_event_detail),
    path(f"{P}/analysis/key-event-reviews", api_key_events.reviews),
    path(f"{P}/analysis/key-event-reviews/<int:review_id>", api_key_events.review_detail),
    path(f"{P}/analysis/source-origins", api_origins.origins),
    path(f"{P}/analysis/source-origins/<str:local_id>", api_origins.origin_detail),
    path(f"{P}/analysis/source-origins/<str:local_id>/members", api_origins.origin_members),
    path(f"{P}/analysis/source-origin-members/<int:member_id>", api_origins.member_detail),
    path(f"{P}/analysis/impact", api_origins.impact),
    path(f"{P}/analysis/gaps", api_gaps.gaps),
    path(f"{P}/analysis/gaps/tasks", api_gaps.gap_tasks),
    path(f"{P}/analysis/overview", api_gaps.overview),
]

# Suggestions (review queue, deterministic rules, AI runs) and search terms (api_suggestions).
from . import api_search_terms, api_suggestion_runs, api_suggestions  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/suggestions", api_suggestions.suggestions),
    path(f"{P}/analysis/suggestions/rules", api_search_terms.run_rules),
    path(f"{P}/analysis/suggestions/<str:local_id>", api_suggestions.suggestion_detail),
    path(f"{P}/analysis/suggestions/<str:local_id>/review", api_suggestions.review),
    path(f"{P}/analysis/suggestion-runs", api_suggestion_runs.runs),
    path(f"{P}/analysis/suggestion-runs/<str:run_id>", api_suggestion_runs.run_detail),
    path(f"{P}/analysis/search-terms", api_search_terms.search_terms),
    path(f"{P}/analysis/search-terms/<int:term_id>", api_search_terms.search_term_detail),
]

# Frozen, audience-cleared exports (api_exports).
from . import api_exports  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/exports", api_exports.exports),
    path(f"{P}/analysis/exports/<str:local_id>", api_exports.export_detail),
    path(f"{P}/analysis/exports/<str:local_id>/files/<str:name>", api_exports.export_file),
]

# Argdown exchange (api_argdown): export reasoning as Argdown text; import only as reviewable suggestions.
from . import api_argdown  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/argdown", api_argdown.export_argdown),
    path(f"{P}/analysis/argdown/import", api_argdown.import_argdown),
]

# Pattern hypotheses and the storyline view (api_patterns).
from . import api_patterns  # noqa: E402

urlpatterns += [
    path(f"{P}/analysis/patterns", api_patterns.patterns),
    path(f"{P}/analysis/patterns/<str:local_id>", api_patterns.pattern_detail),
    path(f"{P}/analysis/patterns/<str:local_id>/members", api_patterns.pattern_members),
    path(f"{P}/analysis/pattern-members/<int:member_id>", api_patterns.member_detail),
    path(f"{P}/analysis/storyline", api_patterns.storyline),
]

from . import api_documents, api_facts, api_mention_reviews, api_mentions, api_transactions  # noqa: E402
from . import api_reconciliation, api_reference_review, api_timeline_review  # noqa: E402

JOBS = f"{P}/intelligence/jobs"
urlpatterns += [
    path(f"{P}/intelligence/facts", api_facts.facts),
    path(f"{P}/intelligence/facts/chronology", api_facts.chronology),
    path(f"{P}/intelligence/facts/<str:local_id>/chronology", api_facts.chronology_proposal),
    path(f"{P}/intelligence/transactions", api_transactions.transactions),
    path(f"{P}/intelligence/transactions/csv", api_transactions.export_transactions),
    path(f"{P}/intelligence/reconciliation", api_reconciliation.invoices),
    path(f"{P}/intelligence/reconciliation/<int:invoice_id>", api_reconciliation.invoice_detail),
    path(f"{P}/intelligence/reconciliation/<int:invoice_id>/preview", api_reconciliation.preview_allocations),
    path(f"{P}/intelligence/reconciliation/<int:invoice_id>/<int:allocation_id>/undo", api_reconciliation.undo),
    path(f"{P}/intelligence/references/<int:anchor_id>", api_reference_review.references),
    path(f"{P}/intelligence/references/<int:anchor_id>/leads", api_reference_review.reference_leads),
    path(f"{P}/intelligence/event-links/<int:event_id>", api_timeline_review.event_links),
    path(f"{P}/intelligence/name-rejections", api_mentions.name_rejections),
    path(JOBS, api_documents.documents),
    path(f"{JOBS}/history", api_documents.document_history),
    path(f"{JOBS}/<uuid:pk>", api_documents.document_job),
    path(f"{JOBS}/<uuid:pk>/layout/<int:item_id>", api_documents.layout),
    path(f"{JOBS}/<uuid:pk>/results", api_documents.results),
    path(f"{JOBS}/<uuid:pk>/results/<int:row_id>/review", api_documents.review_row),
    # Names and dates. Every route sits above the catch-all, which would otherwise answer with the job status.
    path(f"{JOBS}/<uuid:pk>/mentions", api_mentions.mentions),
    path(f"{JOBS}/<uuid:pk>/mentions/groups", api_mentions.groups),
    path(f"{JOBS}/<uuid:pk>/mentions/next", api_mentions.next_mention),
    path(f"{JOBS}/<uuid:pk>/mentions/identifiers", api_mentions.identifiers),
    path(f"{JOBS}/<uuid:pk>/mentions/bulk", api_mention_reviews.bulk),
    path(f"{JOBS}/<uuid:pk>/mentions/<int:mid>/review", api_mention_reviews.review),
    path(f"{JOBS}/<uuid:pk>/name-rejections/withdraw", api_mention_reviews.withdraw),
    path(f"{JOBS}/<uuid:pk>/<str:action>", api_documents.document_job),
]
