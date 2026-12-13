from django.apps import AppConfig


class PeopleConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.people"
    label = "people"
    verbose_name = "People in a case: lawyers, witnesses and others"

    def ready(self) -> None:
        from caseorg_core.cases import case_people

        from . import case_people as legal_people

        case_people.register_members("case_roles", legal_people.members)
        case_people.register_adder(legal_people.add_mentioned)
