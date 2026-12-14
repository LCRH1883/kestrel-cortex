from django.apps import AppConfig


class BindersConfig(AppConfig):
    name = "caseorg_legal.binders"
    label = "binders"

    def ready(self) -> None:
        from caseorg_core.audit import actions
        from caseorg_core.documents import item_flags, kept_uses
        from caseorg_core.sync import hooks

        from . import chat_exhibit_links, sync
        from . import kept_uses as binder_kept_uses
        from .models import BinderEdition

        hooks.register_snapshot(BinderEdition, sync, members=sync.MEMBERS.values())
        # "Source changed" on an exhibit copy of chat messages, in the evidence list and details.
        item_flags.register("chat_exhibit_source_changed", chat_exhibit_links.item_flags)
        # Frozen editions, court exhibits and exhibit copies that keep an item when its use here is withdrawn.
        kept_uses.register("binders", binder_kept_uses.kept_uses)
        # Activity log: plain words for this module's actions (codes in services.py).
        actions.register("binder.edition_frozen", "Froze a binder edition", area="binder", area_words="Binders")
        actions.register("export.hearing_pack", "Exported a hearing pack")
