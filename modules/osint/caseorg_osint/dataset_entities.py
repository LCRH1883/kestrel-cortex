"""Add analyst-selected CSV records as individually cited entity observations."""

from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .entity_models import Entity
from .entity_service import from_record


class SelectedRecords(serializers.Serializer):
    records = serializers.ListField(child=serializers.IntegerField(min_value=2, max_value=2_147_483_647),
                                    min_length=1, max_length=50)
    kind = serializers.ChoiceField(choices=Entity.Kind.choices)
    namespace = serializers.CharField(max_length=512, allow_blank=True, default="")

    def validate_records(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Select each record once.")
        return value


@never_cache
@api_view(["POST"])
@transaction.atomic
def add_records(request, investigation_id, dataset_id):
    investigation = _investigation(request.user, investigation_id, lock=True)
    form = SelectedRecords(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    verified = set()
    entities = []
    for number in fields["records"]:
        entity, created = from_record(investigation, request.user, dataset_id=dataset_id, record=number,
                                      kind=fields["kind"], namespace=fields["namespace"], verified_originals=verified)
        entities.append({"id": entity.pk, "record": number, "label": entity.label, "created": created})
    return Response({"entities": entities}, status=201 if any(e["created"] for e in entities) else 200)
