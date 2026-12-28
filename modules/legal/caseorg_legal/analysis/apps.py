from django.apps import AppConfig

from caseorg_core.cases.apps import CASEFLEET_CAPABILITY

# Legal tables the CaseFleet release added; an older copy is held back from them like core's (casefleet-v1).
CASEFLEET_LEGAL_MODELS = frozenset({
    "analysis.ClaimTemplate", "analysis.ClaimTemplateElement", "testimony.Excerpt", "testimony.ExcerptIssue",
})


class AnalysisConfig(AppConfig):
    name = "caseorg_legal.analysis"
    label = "analysis"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from django.db.models.signals import post_save

        from caseorg_core.ai.models import Proposal
        from caseorg_core.audit import actions
        from caseorg_core.citations import sheet_sync
        from caseorg_core.citations.models import Anchor
        from caseorg_core.sync import hooks

        from caseorg_legal.arguments.models import EvidenceUse

        from .document_models import TransactionDecision
        from .mention_models import MentionDecision
        from .models import GraphSuggestion, LinkBasis, SuggestionCitation, SuggestionReview
        from .services import decision_anchors, decision_sync, document_jobs, link_basis_sync, link_jobs, mention_sync

        from .services import timeline_result_sync, timeline_sync
        from .services import legacy_link_sync, link_conflicts, link_reconciliation, link_target_changes

        from .services import statement_ai_answer
        from .services.comparisons import register_sync_scope

        register_sync_scope()
        hooks.require_capability_for_models("statement-comparisons-v1", frozenset({
            "analysis.StatementComparison", "analysis.StatementComparison_accounts",
        }))
        hooks.require_capability_for_models("statement-answers-v1", frozenset({"analysis.StatementPairAnswer"}))
        hooks.register_capability(statement_ai_answer.CAPABILITY, required_for=statement_ai_answer.needs_capability)
        hooks.require_capability_for_models("court-links-v1", frozenset({
            "analysis.ReliefBasis", "analysis.RulingLink",
        }))
        link_target_changes.register()

        hooks.register_merge_parts(self.get_model("FactualProposition"), (
            ("Fact", ("text", "original_text")), ("Number", ("proceeding", "local_id")),
            ("Brought by", ("advanced_by", "paragraph")),
        ))
        hooks.register_merge_parts(self.get_model("Incident"), (("Number", ("proceeding", "local_id")),))
        hooks.register_merge_parts(self.get_model("LegalElement"), (("Place", ("claim", "parent", "order")),))
        hooks.register_merge_parts(self.get_model("KeyEventReview"), (
            ("Event", ("proceeding", "event", "incident")), ("Priority", ("priority", "reviewed_by")),
        ))

        from caseorg_core.cases import hooks as case_hooks

        def add_claim_templates(proceeding, user):
            from .services.templates import apply_to_new_case

            apply_to_new_case(proceeding, user)

        case_hooks.on_case_started("analysis.claim_templates", add_claim_templates)

        from caseorg_core.ai.services.tools import register_tools

        from . import ai_tools

        register_tools(ai_tools.DISPATCHERS, ai_tools.TOOL_DEFINITIONS)

        post_save.connect(document_jobs.reading_finished, sender="extraction.ExtractionRun",
                          dispatch_uid="analysis.resume_waiting_statements")

        post_save.connect(link_jobs.reading_finished, sender="extraction.ExtractionRun",
                          dispatch_uid="analysis.queue_reading_links")
        post_save.connect(link_jobs.grant_saved, sender="documents.UseGrant",
                          dispatch_uid="analysis.queue_granted_reading_links")
        for sender in ("analysis.ElementProposition", "analysis.FactualProposition", "analysis.PropositionPosition",
                       "cases.ClaimIssue", "cases.ClaimParagraph", "cases.Position",
                       "register.ParagraphClaimLink", "register.ParagraphFactLink", "register.ParagraphAnchor",
                       "register.ResponseMatch", "register.DocumentFamilyVersion"):
            post_save.connect(link_jobs.target_changed, sender=sender, dispatch_uid=f"analysis.queue_links.{sender}")

        hooks.register_snapshot(Anchor, decision_anchors, members=())
        for model in (GraphSuggestion, SuggestionCitation, SuggestionReview):
            hooks.register_snapshot(model, timeline_sync, members=())
        for model in timeline_result_sync.MODELS:
            hooks.register_snapshot(model, timeline_result_sync, members=())
        hooks.register_capability(
            timeline_sync.CAPABILITY,
            required_for=lambda change: timeline_sync.MARKER in change or timeline_result_sync.MARKER in change,
        )
        hooks.register_snapshot(TransactionDecision, decision_sync, members=())
        hooks.register_snapshot(MentionDecision, mention_sync, members=())
        hooks.register_capability(
            "claim-event-v1",
            required_for=lambda change: change.get("model") == "analysis.GraphSuggestion"
            and (change.get("fields") or {}).get("kind") == "claim_event",
        )
        hooks.register_capability(
            "ledger-credit-v1",
            required_for=lambda change: change.get("model") == "analysis.GraphSuggestion"
            and (change.get("fields") or {}).get("rule") == "reported-ledger-credit-v1",
        )
        hooks.register_capability(sheet_sync.CAPABILITY, required_for=lambda change: "sheet_anchor" in change)
        hooks.register_capability(sheet_sync.READING_CAPABILITY, required_for=lambda change: "reading_anchor" in change)
        hooks.register_capability(
            "statement-reviews-v1",
            required_for=lambda change: "statement_anchor" in change
            or change.get("model") == TransactionDecision._meta.label,
        )
        hooks.register_capability(
            "mention-reviews-v1",
            required_for=lambda change: "mention_anchor" in change
            or change.get("model") == MentionDecision._meta.label,
        )

        hooks.register_linked_review(Proposal, link_conflicts)
        hooks.register_linked_review(EvidenceUse, link_conflicts)
        # Legal tables the CaseFleet release added join core's capability (see caseorg_core.cases.apps).
        hooks.require_capability_for_models(CASEFLEET_CAPABILITY, CASEFLEET_LEGAL_MODELS)
        hooks.register_capability("evidence-use-reference-v1", required_for=legacy_link_sync.has_reference)
        hooks.register_capability(
            "evidence-link-identity-v1", required_for=lambda change: legacy_link_sync.MARKER in change,
        )
        hooks.register_reconciler(Proposal, link_reconciliation.reconcile_proposal)
        hooks.register_push_comparison(
            EvidenceUse, link_basis_sync.compare_use, link_basis_sync.reviewed_use,
            visible=link_basis_sync.visible_use_conflict,
        )
        hooks.register_snapshot(EvidenceUse, link_basis_sync, members=())
        hooks.register_snapshot(Proposal, link_basis_sync, members=())
        hooks.register_snapshot(LinkBasis, link_basis_sync, members=())
        hooks.register_capability(
            "evidence-link-basis-v1",
            required_for=lambda change: "evidence_link_anchor" in change
            or change.get("model") == LinkBasis._meta.label
            or (change.get("model") == "ai.Proposal"
                and bool((change.get("fields", {}).get("payload") or {}).get("link_basis"))),
        )

        actions.register("export.analysis_frozen", "Prepared an analysis export")

        from caseorg_core.ai.services import rejections

        from .services.suggestions import rejected_reasons

        rejections.register_source(rejected_reasons)
        actions.register("analysis.transactions_exported", "Exported private transactions",
                         area="analysis", area_words="Analysis")
        for key, label in (("started", "Started statement analysis"), ("failed", "Statement analysis failed"),
                           ("cancel", "Cancelled statement analysis"), ("retry", "Retried statement analysis"),
                           ("needs_sources", "Requested more statement evidence"),
                           ("accept", "Accepted a transaction"), ("reject", "Rejected a transaction")):
            actions.register(f"analysis.documents_{key}", label, area="analysis", area_words="Analysis")
        for key, label in (("started", "Started finding names and dates"), ("failed", "Finding names and dates failed"),
                           ("cancel", "Cancelled finding names and dates"),
                           ("retry", "Retried finding names and dates")):
            actions.register(f"analysis.mentions_{key}", label, area="analysis", area_words="Analysis")
        for key, label in (("linked", "Linked a name to a person"), ("none_of_them", "Ruled out the people offered"),
                           ("not_person", "Marked text as not a person's name"),
                           ("created", "Recorded a new person named in a document"),
                           ("date_reading", "Chose a date reading"), ("keep_readings", "Kept a date's wording"),
                           ("not_date", "Marked text as not a date")):
            actions.register(f"analysis.mentions_{key}", label, area="analysis", area_words="Analysis")
        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from caseorg_core.search import record_filters

        from .services import search_filters
        from .services.propositions import search_provider

        record_filters.register(search_filters)
        providers.register("proposition", search_provider)

        from .services.incidents import search_provider as incident_search

        providers.register("incident", incident_search)

        from .services.inference_search import search_provider as inference_search

        providers.register("inference", inference_search)

        from .services.search_terms import search_provider as term_search

        providers.register("analysis_term", term_search)

        # The "proof_concern" AI proposal (Check the proof of an allegation) adds a follow-up task when accepted.
        from .proof_concern_handlers import register_proof_concern_handler

        register_proof_concern_handler()
