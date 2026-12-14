"""Demo data: applications add no demo rows, but removes applications made in demo cases first, because their
respondent picks hold the case's parties and groups."""

from .models import Application


def remove_synthetic() -> int:
    return Application.objects.filter(proceeding__is_synthetic=True).delete()[0]
