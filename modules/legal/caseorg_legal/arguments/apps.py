from django.apps import AppConfig


class ArgumentsConfig(AppConfig):
    name = "caseorg_legal.arguments"
    label = "arguments"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.chats.services.changes import register_use_provider
        from caseorg_core.citations import carry as passage_carry
        from caseorg_core.citations import ocr_review
        from caseorg_core.documents import item_uses
        from caseorg_core.documents.flags import register_link_filter

        from caseorg_core.cases import extensions
        from caseorg_core.sync import hooks

        from . import carry, services, uses
        from .flag_filters import filter_evidence_links
        from .services import argument_search_provider, chat_reading_uses, claim_uses_for_page
        from .sources import SourceScope

        # Evidence links and arguments on core's claim, chronology and AI reads.
        extensions.visible_uses.register(services.visible_uses)
        extensions.source_scope.register(SourceScope)
        extensions.evidence_counts.register(services.counts_by_claim)
        extensions.worksheet_evidence.register(services.worksheet_evidence)
        extensions.arguments_for.register(services.arguments_for)

        # Where a file is used: the legal names of the groups, and the records of this app.
        item_uses.name_group(item_uses.CLAIMS, "Claims and facts")
        item_uses.name_group(item_uses.WRITING, "Arguments and drafts")
        item_uses.name_group(item_uses.RECORDS, "Court papers and binders")
        item_uses.register("claims", uses.claims_and_facts, order=10)
        item_uses.register("arguments", uses.arguments, order=30)

        hooks.register_merge_parts(self.get_model("Argument"), (
            ("Claim", ("proceeding", "claim")), ("Side", ("side", "party")),
        ))

        register_link_filter(filter_evidence_links)
        register_use_provider("evidence_uses", chat_reading_uses)

        # Evidence links and reasoning sources follow a passage onto a replaced file's new version.
        passage_carry.register("evidence_uses", in_use=carry.uses_in_use, move=carry.move_uses)
        passage_carry.register("reasoning_sources", in_use=carry.reasoning_in_use, move=carry.move_reasoning)

        ocr_review.register_mutable_usage("evidence_uses", carry.review_uses)
        ocr_review.register_mutable_usage("reasoning_sources", carry.review_reasoning)
        ocr_review.register_mutable_usage("proposition_positions", carry.review_positions)
        ocr_review.register_readonly_usage("pinned_evidence_uses", carry.review_pinned_use_counts)

        # Paper lookup shows which claims cite a binder page. Optional dependency.
        try:
            from caseorg_legal.binders.services import register_claim_use_provider
        except ImportError:
            pass
        else:
            register_claim_use_provider(claim_uses_for_page)

        # Search finds this proceeding's arguments. Optional dependency.
        try:
            from caseorg_core.search import providers

            providers.register("argument", argument_search_provider)
        except (ImportError, AttributeError):
            pass

        # Register legal proposal handlers (argument, evidence_use) into core's AI proposals framework.
        try:
            from .proposal_handlers import register_legal_proposal_handlers

            register_legal_proposal_handlers()
        except ImportError:
            pass
