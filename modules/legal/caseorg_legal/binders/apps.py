from django.apps import AppConfig


class BindersConfig(AppConfig):
    name = "caseorg_legal.binders"
    label = "binders"

    def ready(self) -> None:
        from caseorg_core.audit import actions
        from caseorg_core.citations import ocr_review
        from caseorg_core.correspondence.services.search_scopes import register_version_selector
        from caseorg_core.documents import item_columns, item_flags, item_uses
        from caseorg_core.sync import hooks

        from caseorg_core.cases import extensions

        from . import chat_exhibit_links, services, sync
        from .exhibit_columns import exhibit_columns
        from . import file_places as binder_places
        from . import kept_uses as binder_kept_uses
        from . import order_proposals, uses
        from .models import BinderEdition
        from .placements import search_locations
        from .search_provider import versions_for_binder

        register_version_selector("binder", versions_for_binder)
        # Paper locations and case labels, for search, correspondence and the AI tools.
        extensions.placements_for.register(services.placements_for)
        extensions.search_locations.register(search_locations)
        extensions.aliases_for.register(services.aliases_for)
        extensions.resolve_location.register(services.resolve)

        order_proposals.register()  # AI suggestions of another order for a binder
        hooks.register_snapshot(BinderEdition, sync, members=sync.MEMBERS.values())
        # "Source changed" on an exhibit copy of chat messages, in the evidence list and details.
        item_flags.register("chat_exhibit_source_changed", chat_exhibit_links.item_flags)
        # The Exhibit column of the Files list (court exhibit numbers; core cannot read binders).
        item_columns.register("exhibit", exhibit_columns)
        # Where a file is used. ``kept``: frozen editions, court exhibits and exhibit copies that keep an item when its
        # use here is withdrawn. ``places``: the line in Diagnostics.
        item_uses.register("binders", uses.binders, order=70, kept=binder_kept_uses.kept_uses,
                           places=binder_places.places)
        item_uses.register("court_exhibits", uses.court_exhibits, order=65)
        ocr_review.register_readonly_usage("frozen_binders", binder_kept_uses.frozen_binder_anchor_counts)
        # Activity log: plain words for this module's actions (codes in services.py).
        actions.register("binder.edition_frozen", "Froze a binder edition", area="binder", area_words="Binders")
        actions.register("export.hearing_pack", "Exported a hearing pack")
