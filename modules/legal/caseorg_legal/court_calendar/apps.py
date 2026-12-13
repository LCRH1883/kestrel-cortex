from django.apps import AppConfig


class CourtCalendarConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "caseorg_legal.court_calendar"
    label = "court_calendar"
    verbose_name = "Court & trial calendar sync"
