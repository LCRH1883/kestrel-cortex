"""Access to a captured source is specific to its investigation, acquisition and audience."""

from ..models import Investigation
from ..original_models import Acquisition


def open_investigations(user):
    """An investigation in the Trash is closed to every read until it is restored."""
    return Investigation.objects.filter(owner=user, trashed_at__isnull=True)


def owned_acquisitions(investigation, user):
    if not user.is_authenticated:
        return Acquisition.objects.none()
    return Acquisition.objects.filter(
        investigation=investigation, investigation__owner=user, investigation__trashed_at__isnull=True,
    )


def readable_acquisitions(investigation, user, *, for_report=False):
    rows = owned_acquisitions(investigation, user).filter(read_allowed=True, trashed_at__isnull=True)
    return rows.filter(report_allowed=True) if for_report else rows
