from calendar import monthrange
from datetime import date

from rest_framework import serializers

from .report_models import Finding
from .timeline_models import TimelineEvent


class EventFields(serializers.Serializer):
    title = serializers.CharField(max_length=240)
    precision = serializers.ChoiceField(choices=TimelineEvent.Precision.choices)
    date_start = serializers.DateField(required=False, allow_null=True)
    date_end = serializers.DateField(required=False, allow_null=True)
    approximate = serializers.BooleanField(default=False)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, default=Finding.Confidence.UNASSESSED)
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    relationship_id = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=12, default=list)

    def validate_anchor_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Select each citation once.")
        return sorted(ids)


class CreateEvent(EventFields):
    request_id = serializers.UUIDField()
    dataset_id = serializers.IntegerField(min_value=1, required=False)
    row = serializers.IntegerField(min_value=2, required=False)

    def validate(self, fields):
        if ("dataset_id" in fields) != ("row" in fields):
            raise serializers.ValidationError({"row": "Choose both the CSV edition and the record number."})
        if not fields["anchor_ids"] and "dataset_id" not in fields:
            raise serializers.ValidationError({"anchor_ids": "Choose at least one saved citation."})
        return fields


class TimelineQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=20)
    event_id = serializers.IntegerField(min_value=1, required=False)
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    original_id = serializers.IntegerField(min_value=1, required=False)
    relationship_id = serializers.IntegerField(min_value=1, required=False)


def normalize_period(fields, current=None):
    """Store comparable bounds without giving a partial date more precision than the analyst supplied."""
    precision = fields.get("precision", getattr(current, "precision", None))
    if precision == TimelineEvent.Precision.UNKNOWN:
        if fields.get("date_start") or fields.get("date_end") or fields.get("approximate"):
            raise serializers.ValidationError({"precision": "An undated event cannot have a date or approximation."})
        fields.update(date_start=None, date_end=None, approximate=False)
        return
    start = fields.get("date_start", getattr(current, "date_start", None))
    if not start:
        raise serializers.ValidationError({"date_start": "Choose a start date for this precision."})
    if precision == TimelineEvent.Precision.RANGE:
        # Changing a day/month/year into a range requires an explicitly reviewed upper bound.
        previous_end = current.date_end if current and current.precision == precision else None
        end = fields.get("date_end", previous_end)
        if not end or end < start:
            raise serializers.ValidationError({"date_end": "Choose an end date on or after the start date."})
    else:
        if precision == TimelineEvent.Precision.MONTH:
            start = start.replace(day=1)
            end = start.replace(day=monthrange(start.year, start.month)[1])
        elif precision == TimelineEvent.Precision.YEAR:
            start, end = date(start.year, 1, 1), date(start.year, 12, 31)
        else:
            end = start
        if fields.get("date_end") not in (None, end):
            raise serializers.ValidationError({"date_end": "Choose range precision to supply a separate end date."})
    fields.update(date_start=start, date_end=end)
