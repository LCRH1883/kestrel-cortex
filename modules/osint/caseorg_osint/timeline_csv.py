"""Pin an event to the name and date cells in the selected public-record edition."""

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from .documents import scope


def record_citations(investigation, user, dataset_id, row, *, verified_originals=None):
    dataset = get_object_or_404(scope.datasets(investigation, user), pk=dataset_id)
    record = get_object_or_404(dataset.records, number=row)
    columns = [col for col in (dataset.mapping["date"], dataset.mapping["label"])
               if col is not None and record.values[col].strip()]
    if not columns:
        raise ValidationError({"row": "Both mapped cells are empty. Save a citation to another cell to start this event."})
    anchors = scope.pin_record_cells(investigation, user, record, columns, verified_originals=verified_originals)
    return [anchor.pk for anchor in anchors.values()]
