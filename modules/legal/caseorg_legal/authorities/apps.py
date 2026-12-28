from django.apps import AppConfig


class AuthoritiesConfig(AppConfig):
    name = "caseorg_legal.authorities"
    label = "authorities"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from caseorg_core.cases import extensions
        from caseorg_core.citations import carry as passage_carry
        from caseorg_core.citations import ocr_review

        from . import carry, services
        from .models import Authority

        extensions.authorities_for_claim.register(services.uses_for_claim)
        extensions.list_authorities.register(services.list_authorities)
        extensions.authority_detail.register(
            lambda authority_id, proceeding: services.authority_detail(
                Authority.objects.get(id=authority_id), proceeding)
        )

        # A pinpoint follows its passage onto a replaced file only under the same number (carry.py).
        passage_carry.register("authority_pinpoints", in_use=carry.pinpoints_in_use, move=carry.move_pinpoints)
        ocr_review.register_mutable_usage("authority_pinpoints", carry.review_pinpoints)

        try:
            from caseorg_core.search import providers
        except ImportError:  # search app not present
            return
        from .services import search_provider

        try:
            providers.register("authority", search_provider)
        except AttributeError:
            return
