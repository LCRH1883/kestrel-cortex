"""Demo data: relief adds no demo rows, but removes relief recorded in demo cases so their parties and groups
can be deleted."""

from .models import ReliefSought


def remove_synthetic() -> int:
    return ReliefSought.objects.filter(proceeding__is_synthetic=True).delete()[0]
