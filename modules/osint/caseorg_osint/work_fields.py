"""Shared validation and creation fingerprints for manual and template tasks."""

import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from rest_framework import serializers

from .work_models import WorkItem


class WorkFields(serializers.Serializer):
    kind = serializers.ChoiceField(choices=WorkItem.Kind.choices, default=WorkItem.Kind.TASK)
    title = serializers.CharField(max_length=240)
    notes = serializers.CharField(max_length=4000, allow_blank=True, default="")
    next_step = serializers.CharField(max_length=1000, allow_blank=True, default="")
    priority = serializers.ChoiceField(choices=WorkItem.Priority.choices, default=WorkItem.Priority.NORMAL)
    status = serializers.ChoiceField(choices=WorkItem.Status.choices, default=WorkItem.Status.OPEN)
    due_on = serializers.DateField(allow_null=True, default=None)
    follow_up_on = serializers.DateField(allow_null=True, default=None)
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=12, default=list)

    def validate_anchor_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Select each citation once.")
        return sorted(ids)


def work_fingerprint(fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True, cls=DjangoJSONEncoder).encode()).hexdigest()
