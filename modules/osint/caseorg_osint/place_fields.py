import math

from rest_framework import serializers

from .place_models import MAX_RADIUS_KM, PlaceObservation
from .report_models import Finding


class CoordinateNumber(serializers.FloatField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if isinstance(data, bool) or not math.isfinite(value):
            self.fail("invalid")
        return value


class PlaceFields(serializers.Serializer):
    title = serializers.CharField(max_length=240)
    precision = serializers.ChoiceField(choices=PlaceObservation.Precision.choices)
    latitude = CoordinateNumber(min_value=-90, max_value=90, required=False, allow_null=True)
    longitude = CoordinateNumber(min_value=-180, max_value=180, required=False, allow_null=True)
    radius_km = CoordinateNumber(min_value=0, max_value=MAX_RADIUS_KM, required=False, allow_null=True)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, default=Finding.Confidence.UNASSESSED)
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    entity_id = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    event_id = serializers.IntegerField(min_value=1, allow_null=True, default=None)
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=12)

    def validate_anchor_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Select each citation once.")
        return sorted(ids)

    def validate(self, fields):
        if not fields:
            raise serializers.ValidationError("Choose a place field to update.")
        if self.partial and not {"precision", "latitude", "longitude", "radius_km"} & fields.keys():
            return fields
        precision = fields.get("precision", getattr(self.instance, "precision", None))
        if precision == PlaceObservation.Precision.UNKNOWN:
            if any(fields.get(key) is not None for key in ("latitude", "longitude", "radius_km")):
                raise serializers.ValidationError({"precision": "An unknown location cannot have coordinates or a radius."})
            fields.update(latitude=None, longitude=None, radius_km=None)
            return fields

        for key in ("latitude", "longitude"):
            value = fields.get(key, getattr(self.instance, key, None))
            if value is None:
                raise serializers.ValidationError({key: "Supply both latitude and longitude for this location."})
            fields[key] = value
        if precision == PlaceObservation.Precision.AREA:
            radius = fields.get("radius_km", getattr(self.instance, "radius_km", None))
            if radius is None or radius <= 0:
                raise serializers.ValidationError({"radius_km": "Supply a positive radius in kilometres for an area."})
            fields["radius_km"] = radius
        else:
            if fields.get("radius_km") is not None:
                raise serializers.ValidationError({"radius_km": "Only an approximate area can have a radius."})
            fields["radius_km"] = None
        return fields


class CreatePlace(PlaceFields):
    request_id = serializers.UUIDField()


class PlacesQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=20)
    place_id = serializers.IntegerField(min_value=1, required=False)
    original_id = serializers.IntegerField(min_value=1, required=False)
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    entity_id = serializers.IntegerField(min_value=1, required=False)
    event_id = serializers.IntegerField(min_value=1, required=False)
